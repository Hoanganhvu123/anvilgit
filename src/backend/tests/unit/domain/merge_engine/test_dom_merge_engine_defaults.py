"""Defaults JSON validation for domain `merge_engine`."""

from __future__ import annotations

import json
from pathlib import Path


def test_merge_engine_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "merge_engine"
    data = json.loads((base / "batches" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "merge_engine"
    assert data["enabled"] is True
