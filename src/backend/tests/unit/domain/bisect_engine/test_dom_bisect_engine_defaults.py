"""Defaults JSON validation for domain `bisect_engine`."""

from __future__ import annotations

import json
from pathlib import Path


def test_bisect_engine_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "bisect_engine"
    data = json.loads((base / "splitters" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "bisect_engine"
    assert data["enabled"] is True
