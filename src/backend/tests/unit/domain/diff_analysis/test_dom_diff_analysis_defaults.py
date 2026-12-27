"""Defaults JSON validation for domain `diff_analysis`."""

from __future__ import annotations

import json
from pathlib import Path


def test_diff_analysis_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "diff_analysis"
    data = json.loads((base / "hunks" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "diff_analysis"
    assert data["enabled"] is True
