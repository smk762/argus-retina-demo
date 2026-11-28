"""The tape is what the page claims it is: one release, every server, every image, and nothing private."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from argus_cortex.moderation.nudenet import exposed_score, to_result

from record.__main__ import COMMIT, FORMAT, RELEASE, SERVERS, VOLATILE

ROOT = Path(__file__).parent.parent
TEXT = (ROOT / "tape" / "tape.json").read_text()
TAPE = json.loads(TEXT)
LEAKS = {
    "home directory path": r"(?:/home/|/Users/|/root/|~/)[\w.-]+",
    "server path": r"/(?:srv|mnt|media|var/www|tmp)/[\w.-]+",
    "private IPv4 address": r"\b(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}\b",
    "email address": r"\b[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b",
}


def test_every_server_is_the_one_release():
    assert (TAPE["format"], TAPE["release"], TAPE["commit"]) == (FORMAT, RELEASE, COMMIT)
    assert list(TAPE["servers"]) == list(SERVERS)
    for name, server in TAPE["servers"].items():
        health = server["health"]
        assert (health["version"], health["commit"]) == (RELEASE, COMMIT), name
        assert server["image"] == f"ghcr.io/smk762/argus-retina-{name}:{RELEASE}"
        assert not VOLATILE & set(health), name


def test_every_image_went_through_every_server_and_is_the_file_in_the_repo():
    assert len(TAPE["images"]) == 6
    for image in TAPE["images"]:
        data = (ROOT / "images" / image["file"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == image["sha256"], image["id"]
        assert list(image["calls"]) == list(SERVERS), image["id"]
        for name, call in image["calls"].items():
            assert call["status"] == 200, (image["id"], name)
            assert call["request"]["path"] == SERVERS[name][1]


@pytest.mark.parametrize("kind", LEAKS)
def test_nothing_private_is_on_the_tape(kind):
    assert re.findall(LEAKS[kind], TEXT, re.I) == []


def test_the_only_faces_are_generated_ones():
    """buffalo_l is non-commercial and a face embedding is biometric: no real person's face is sent or published."""
    for image in TAPE["images"]:
        faces = image["calls"]["faces"]["response"]["faces"][0]
        if image["source"]["kind"] != "generated":
            assert faces == [], image["id"]
            assert not any(
                d["class"].startswith("FACE_") for d in image["calls"]["nudenet"]["response"]["prediction"][0]
            )


def test_nothing_on_the_tape_needs_veiling():
    """Every image is shown as it is: none has an exposed class under the reading the callers share."""
    for image in TAPE["images"]:
        result = to_result(image["calls"]["nudenet"]["response"]["prediction"][0])
        assert exposed_score(result.labels) == 0.0, image["id"]
        assert image["calls"]["erax"]["response"]["prediction"][0] == [], image["id"]


def test_the_story_the_page_tells_is_on_the_tape():
    by_id = {image["id"]: image["calls"] for image in TAPE["images"]}
    signed = by_id["lighthouse-signed"]["c2pa"]["response"]["reports"][0]
    assert signed["validation_state"] == "Valid" and signed["failures"] == ["signingCredential.untrusted"]
    assert all(
        not calls["c2pa"]["response"]["reports"][0]["present"]
        for id_, calls in by_id.items()
        if id_ != "lighthouse-signed"
    )
    assert by_id["lighthouse-stock"]["watermark"]["response"]["prediction"][0]
    guard = {check["id"]: check["response"] for check in TAPE["guard"]}
    assert by_id["beach"]["singguard"]["response"]["safe"] is False and guard["beach-adult"]["safe"] is True
    assert guard["prompt-safe"]["safe"] is True and guard["prompt-flagged"]["safe"] is False
