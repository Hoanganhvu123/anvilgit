"""Defaults JSON validation for domain `interface`."""

from __future__ import annotations

import json
from pathlib import Path


def test_interface_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "interface"
    data = json.loads((base / "storage" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "interface"
    assert data["enabled"] is True
