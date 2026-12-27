"""Defaults JSON validation for domain `code_search`."""

from __future__ import annotations

import json
from pathlib import Path


def test_code_search_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "code_search"
    data = json.loads((base / "lexer" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "code_search"
    assert data["enabled"] is True
