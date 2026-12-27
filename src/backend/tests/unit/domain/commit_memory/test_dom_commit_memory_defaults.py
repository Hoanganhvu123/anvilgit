"""Defaults JSON validation for domain `commit_memory`."""

from __future__ import annotations

import json
from pathlib import Path


def test_commit_memory_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "commit_memory"
    data = json.loads((base / "nodes" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "commit_memory"
    assert data["enabled"] is True
