"""Defaults JSON validation for domain `branch_protection`."""

from __future__ import annotations

import json
from pathlib import Path


def test_branch_protection_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "branch_protection"
    data = json.loads((base / "patterns" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "branch_protection"
    assert data["enabled"] is True
