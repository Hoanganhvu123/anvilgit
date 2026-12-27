"""Defaults JSON validation for domain `graph`."""

from __future__ import annotations

import json
from pathlib import Path


def test_graph_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "graph"
    data = json.loads((base / "nodes" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "graph"
    assert data["enabled"] is True
