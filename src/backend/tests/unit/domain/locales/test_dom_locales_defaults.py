"""Defaults JSON validation for domain `locales`."""

from __future__ import annotations

import json
from pathlib import Path


def test_locales_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "locales"
    data = json.loads((base / "en_core" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "locales"
    assert data["enabled"] is True
