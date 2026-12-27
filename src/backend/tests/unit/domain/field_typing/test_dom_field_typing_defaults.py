"""Defaults JSON validation for domain `field_typing`."""

from __future__ import annotations

import json
from pathlib import Path


def test_field_typing_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "field_typing"
    data = json.loads((base / "git_refs" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "field_typing"
    assert data["enabled"] is True
