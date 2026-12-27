"""Schema manifest test for `ci_runner` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_ci_runner_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "ci_runner"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "ci_runner"
    assert manifest["version"] == "1.0.0"
