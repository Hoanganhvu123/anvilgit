"""Defaults JSON validation for domain `custom`."""

from __future__ import annotations

import json
from pathlib import Path


def test_custom_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "custom"
    data = json.loads((base / "specs" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "custom"
    assert data["enabled"] is True
