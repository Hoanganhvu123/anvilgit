"""Defaults JSON validation for domain `logging`."""

from __future__ import annotations

import json
from pathlib import Path


def test_logging_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "logging"
    data = json.loads((base / "formatters" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "logging"
    assert data["enabled"] is True
