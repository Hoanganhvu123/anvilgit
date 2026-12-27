"""Defaults JSON validation for domain `exceptions`."""

from __future__ import annotations

import json
from pathlib import Path


def test_exceptions_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "exceptions"
    data = json.loads((base / "vcs" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "exceptions"
    assert data["enabled"] is True
