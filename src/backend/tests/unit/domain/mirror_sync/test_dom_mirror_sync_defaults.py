"""Defaults JSON validation for domain `mirror_sync`."""

from __future__ import annotations

import json
from pathlib import Path


def test_mirror_sync_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "mirror_sync"
    data = json.loads((base / "discovery" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "mirror_sync"
    assert data["enabled"] is True
