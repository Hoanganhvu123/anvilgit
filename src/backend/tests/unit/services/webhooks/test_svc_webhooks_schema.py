"""Schema manifest test for `webhooks` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_webhooks_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "webhooks"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "webhooks"
    assert manifest["version"] == "1.0.0"
