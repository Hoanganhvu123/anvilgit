"""Defaults JSON validation for domain `serialization`."""

from __future__ import annotations

import json
from pathlib import Path


def test_serialization_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "serialization"
    data = json.loads((base / "canonical" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "serialization"
    assert data["enabled"] is True
