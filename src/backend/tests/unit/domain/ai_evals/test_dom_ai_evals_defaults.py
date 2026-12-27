"""Defaults JSON validation for domain `ai_evals`."""

from __future__ import annotations

import json
from pathlib import Path


def test_ai_evals_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "ai_evals"
    data = json.loads((base / "scorers" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "ai_evals"
    assert data["enabled"] is True
