"""Schema manifest test for `mirrors` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_mirrors_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "mirrors"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "mirrors"
    assert manifest["version"] == "1.0.0"
