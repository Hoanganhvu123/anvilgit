"""Schema manifest test for `telemetry` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_telemetry_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "telemetry"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "telemetry"
    assert manifest["version"] == "1.0.0"
