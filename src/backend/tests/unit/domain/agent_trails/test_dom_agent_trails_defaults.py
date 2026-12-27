"""Defaults JSON validation for domain `agent_trails`."""

from __future__ import annotations

import json
from pathlib import Path


def test_agent_trails_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "agent_trails"
    data = json.loads((base / "rubrics" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "agent_trails"
    assert data["enabled"] is True
