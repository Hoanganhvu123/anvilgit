"""Defaults JSON validation for domain `mcp_protocol`."""

from __future__ import annotations

import json
from pathlib import Path


def test_mcp_protocol_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "mcp_protocol"
    data = json.loads((base / "rpc" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "mcp_protocol"
    assert data["enabled"] is True
