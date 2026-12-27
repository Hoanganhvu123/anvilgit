"""Schema manifest test for `memory_graph` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_memory_graph_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "memory_graph"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "memory_graph"
    assert manifest["version"] == "1.0.0"
