"""Schema manifest test for `billing_quota` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_billing_quota_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "billing_quota"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "billing_quota"
    assert manifest["version"] == "1.0.0"
