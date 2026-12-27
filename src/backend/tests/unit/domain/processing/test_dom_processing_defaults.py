"""Defaults JSON validation for domain `processing`."""

from __future__ import annotations

import json
from pathlib import Path


def test_processing_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "processing"
    data = json.loads((base / "diffs" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "processing"
    assert data["enabled"] is True
