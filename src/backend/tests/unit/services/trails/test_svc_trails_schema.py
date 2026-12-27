"""Schema manifest test for `trails` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_trails_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "trails"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "trails"
    assert manifest["version"] == "1.0.0"
