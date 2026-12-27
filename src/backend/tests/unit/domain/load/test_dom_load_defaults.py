"""Defaults JSON validation for domain `load`."""

from __future__ import annotations

import json
from pathlib import Path


def test_load_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "load"
    data = json.loads((base / "yaml_spec" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "load"
    assert data["enabled"] is True
