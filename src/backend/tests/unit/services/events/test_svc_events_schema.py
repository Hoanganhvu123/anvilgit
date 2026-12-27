"""Schema manifest test for `events` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_events_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "events"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "events"
    assert manifest["version"] == "1.0.0"
