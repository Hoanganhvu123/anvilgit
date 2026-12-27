"""Defaults JSON validation for domain `events`."""

from __future__ import annotations

import json
from pathlib import Path


def test_events_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "events"
    data = json.loads((base / "envelopes" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "events"
    assert data["enabled"] is True
