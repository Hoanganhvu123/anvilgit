"""Schema manifest test for `notifications` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_notifications_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "notifications"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "notifications"
    assert manifest["version"] == "1.0.0"
