"""Schema manifest test for `mcp_hub` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_mcp_hub_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "mcp_hub"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "mcp_hub"
    assert manifest["version"] == "1.0.0"
