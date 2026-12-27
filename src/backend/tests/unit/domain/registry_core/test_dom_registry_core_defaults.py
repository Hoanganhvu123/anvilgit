"""Defaults JSON validation for domain `registry_core`."""

from __future__ import annotations

import json
from pathlib import Path


def test_registry_core_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "registry_core"
    data = json.loads((base / "pypi" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "registry_core"
    assert data["enabled"] is True
