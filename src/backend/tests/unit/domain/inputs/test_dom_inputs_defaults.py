"""Defaults JSON validation for domain `inputs`."""

from __future__ import annotations

import json
from pathlib import Path


def test_inputs_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "inputs"
    data = json.loads((base / "text" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "inputs"
    assert data["enabled"] is True
