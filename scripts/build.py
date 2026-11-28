"""Build the static site into out/: the page, the tape, and the images the tape was recorded from."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).parent.parent
OUT = ROOT / "out"
# Cloudflare Web Analytics is on for the zone, as on dragonhound.dev: its edge adds the beacon script to HTML.
CSP = "; ".join(
    [
        "default-src 'self'", "script-src 'self' https://static.cloudflareinsights.com", "style-src 'self'", "img-src 'self'", "connect-src 'self' https://cloudflareinsights.com",
        "frame-ancestors 'self'", "object-src 'none'", "base-uri 'none'", "form-action 'none'",
    ]
)  # fmt: skip


def once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise SystemExit(f"expected exactly one {old!r}")
    return text.replace(old, new)


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    shutil.copytree(ROOT / "web", OUT)
    shutil.copytree(ROOT / "tape", OUT / "tape")
    (OUT / "images").mkdir()
    for image in json.loads((ROOT / "tape" / "tape.json").read_text())["images"]:
        shutil.copy(ROOT / "images" / image["file"], OUT / "images" / image["file"])

    strip = (ROOT / "web/vendor/dh/dh-strip.html").read_text()
    page = OUT / "index.html"
    page.write_text(once(page.read_text(), "<!-- dh-strip -->", strip[strip.index("<nav") :]))
    (OUT / "_headers").write_text(
        f"/*\n  Content-Security-Policy: {CSP}\n  X-Frame-Options: SAMEORIGIN\n  X-Content-Type-Options: nosniff\n"
        "  Referrer-Policy: strict-origin-when-cross-origin\n  Permissions-Policy: camera=(), geolocation=(), microphone=()\n"
        "  Cross-Origin-Opener-Policy: same-origin\n  Strict-Transport-Security: max-age=31536000\n"
    )
    print(f"built {sum(1 for f in OUT.rglob('*') if f.is_file())} files into {OUT.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
