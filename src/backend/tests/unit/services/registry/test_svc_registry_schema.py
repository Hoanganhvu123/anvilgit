"""Schema manifest test for `registry` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_registry_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "registry"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "registry"
    assert manifest["version"] == "1.0.0"
