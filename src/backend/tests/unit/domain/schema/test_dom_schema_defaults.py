"""Defaults JSON validation for domain `schema`."""

from __future__ import annotations

import json
from pathlib import Path


def test_schema_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "schema"
    data = json.loads((base / "repos" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "schema"
    assert data["enabled"] is True
