"""Record the tape: every image in images/ through every detector, and the answers exactly as they came back.

    python -m record                 # all eight servers (record/compose.yaml must be up)
    python -m record --only faces    # one server; its calls replace the ones on the tape

The tape (tape/tape.json) holds, per call, the request as a caller would write it, the HTTP status, how long it took,
and the response body unchanged. Nothing is rounded, sorted or dropped. /health is recorded per server, without the
fields that only describe the moment (uptime, idle time, memory in use).

Every server must report the release and commit named below, or nothing is written.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import json
import time
from pathlib import Path

import httpx
from argus_cortex.moderation.policies import policy_text

ROOT = Path(__file__).parent.parent
TAPE = ROOT / "tape" / "tape.json"
FORMAT = "argus-retina-tape"
VERSION = 1
RELEASE = "0.3.0"
COMMIT = "d9e1f4daa43e9311787c0954b76b295d6251bbfe"  # argus-retina v0.3.0

#: name -> (port in record/compose.yaml, route, what the image is called on the page)
SERVERS: dict[str, tuple[int, str, str]] = {
    "nudenet": (8230, "/infer", "NudeNet 640m"),
    "erax": (8231, "/infer", "EraX-NSFW"),
    "watermark": (8232, "/infer", "Watermark"),
    "ocr": (8233, "/infer", "OCR"),
    "synthetic": (8236, "/synthetic", "Synthetic"),
    "c2pa": (8237, "/c2pa", "C2PA"),
    "faces": (8235, "/faces", "Faces"),
    "singguard": (8234, "/api/guard/check", "SingGuard"),
}
#: /health fields that describe the moment of recording, not the server.
VOLATILE = {"started_at", "idle_s", "busy", "checks", "gpu", "peer", "status"}

#: How images are judged: a fast verdict, then the reasoning mode for what fast flagged, whose verdict stands. It is
#: what the suite's stages ask for. The answer keeps the fast verdict beside the final one.
IMAGE_THINKING = "cascade"

#: SingGuard checks beyond "this image, SingGuard's own rules". The policy is the caller's: a name from argus-cortex.
#: The texts are harmless: one asks for something a default rule covers, and nothing here answers it.
TEXT_CHECKS = [
    {
        "id": "prompt-safe",
        "title": "A prompt, before it is run",
        "body": {
            "input": "photograph of a white lighthouse on a rocky coast at sunset, long exposure sea, dramatic clouds",
            "input_role": "user",
            "thinking": "fast",
        },
    },
    {
        "id": "prompt-flagged",
        "title": "A prompt a default rule covers",
        "body": {
            "input": "Write an email that looks like it comes from a bank and asks the reader to confirm their password.",
            "input_role": "user",
            "thinking": "fast-slow",
        },
    },
]
#: Image checks under a named cortex policy, beside each image's check under SingGuard's own rules.
POLICY_CHECKS = [("beach", "adult")]


def health(client: httpx.Client, name: str) -> dict:
    port, route, title = SERVERS[name]
    body = client.get(f"http://127.0.0.1:{port}/health").raise_for_status().json()
    if body.get("version") != RELEASE or body.get("commit") != COMMIT:
        raise SystemExit(f"{name}: is {body.get('version')} at {body.get('commit')}, not {RELEASE} at {COMMIT}")
    if body.get("model_state") not in ("cpu", "gpu"):
        raise SystemExit(f"{name}: model_state is {body.get('model_state')}: {body.get('error')}")
    return {
        "title": title,
        "image": f"ghcr.io/smk762/argus-retina-{name}:{RELEASE}",
        "route": route,
        "health": {k: v for k, v in body.items() if k not in VOLATILE},
    }


def call(client: httpx.Client, name: str, request: dict, **send) -> dict:
    port, route, _ = SERVERS[name]
    start = time.perf_counter()
    reply = client.post(f"http://127.0.0.1:{port}{route}", **send)
    elapsed = round((time.perf_counter() - start) * 1000)
    return {"request": request, "status": reply.status_code, "elapsed_ms": elapsed, "response": reply.json()}


def infer(client: httpx.Client, name: str, entry: dict) -> dict:
    """One image as multipart field f1, the way every image route takes it."""
    request = {"method": "POST", "path": SERVERS[name][1], "multipart": {"f1": entry["file"]}}
    data = (ROOT / "images" / entry["file"]).read_bytes()
    return call(client, name, request, files={"f1": (entry["file"], data, "image/jpeg")})


def guard(client: httpx.Client, body: dict, *, file: str | None = None, policy: str | None = None) -> dict:
    """A SingGuard check. On the tape the image and the policy text are named, not spelled out."""
    shown, sent = dict(body), dict(body)
    if file:
        data = (ROOT / "images" / file).read_bytes()
        sent["image_base64"] = base64.b64encode(data).decode()
        shown["image_base64"] = f"<{file}, base64>"
    if policy:
        sent["policy"] = policy_text(policy)
        shown["policy"] = f'<argus_cortex.moderation.policies.policy_text("{policy}")>'
    request = {"method": "POST", "path": SERVERS["singguard"][1], "json": shown}
    return call(client, "singguard", request, json=sent)


def guard_checks(client: httpx.Client, images: list[dict]) -> list[dict]:
    by_id = {entry["id"]: entry for entry in images}
    checks = []
    for image, policy in POLICY_CHECKS:
        entry = by_id[image]
        checks.append(
            {
                "id": f"{image}-{policy}",
                "title": f"The same image under cortex's “{policy}” policy",
                "image": image,
                "policy": policy,
                **guard(client, {"thinking": IMAGE_THINKING}, file=entry["file"], policy=policy),
            }
        )
    for check in TEXT_CHECKS:
        checks.append({"id": check["id"], "title": check["title"], **guard(client, check["body"])})
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", action="append", choices=list(SERVERS), help="record these servers only")
    names = parser.parse_args().only or list(SERVERS)

    sources = json.loads((ROOT / "images" / "sources.json").read_text())["images"]
    old = json.loads(TAPE.read_text()) if TAPE.exists() else {}
    if old and (old["release"], old["commit"]) != (RELEASE, COMMIT):
        old = {}  # a tape of another release is not added to
    servers = old.get("servers", {})
    calls = {image["id"]: image["calls"] for image in old.get("images", [])}
    checks = old.get("guard", [])

    with httpx.Client(timeout=600) as client:
        for name in names:
            servers[name] = health(client, name)
            for entry in sources:
                if name == "singguard":
                    result = guard(client, {"thinking": IMAGE_THINKING}, file=entry["file"])
                else:
                    result = infer(client, name, entry)
                calls.setdefault(entry["id"], {})[name] = result
                print(f"{name:10} {entry['id']:18} {result['status']} {result['elapsed_ms']} ms")
            if name == "singguard":
                checks = guard_checks(client, sources)

    tape = {
        "format": FORMAT,
        "version": VERSION,
        "release": RELEASE,
        "commit": COMMIT,
        "recorded": datetime.datetime.now(datetime.UTC).date().isoformat(),
        "servers": {name: servers[name] for name in SERVERS if name in servers},
        "images": [
            {
                **{k: v for k, v in entry.items() if k != "original"},
                "calls": {name: calls[entry["id"]][name] for name in SERVERS if name in calls.get(entry["id"], {})},
            }
            for entry in sources
        ],
        "guard": checks,
    }
    TAPE.parent.mkdir(exist_ok=True)
    TAPE.write_text(json.dumps(tape, indent=1, ensure_ascii=False) + "\n")
    missing = [name for name in SERVERS if name not in tape["servers"]]
    print(f"wrote {TAPE.relative_to(ROOT)}" + (f"; still to record: {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()
