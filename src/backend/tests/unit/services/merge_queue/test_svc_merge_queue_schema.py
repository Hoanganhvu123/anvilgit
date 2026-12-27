"""Schema manifest test for `merge_queue` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_merge_queue_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "merge_queue"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "merge_queue"
    assert manifest["version"] == "1.0.0"
