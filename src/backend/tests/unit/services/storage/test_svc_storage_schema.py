"""Schema manifest test for `storage` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_storage_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "storage"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "storage"
    assert manifest["version"] == "1.0.0"
