"""Schema manifest test for `worktrees` service."""

from __future__ import annotations

import json
from pathlib import Path


def test_worktrees_manifest_json() -> None:
    root = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "services" / "worktrees"
    manifest = json.loads((root / "schemas" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["service"] == "worktrees"
    assert manifest["version"] == "1.0.0"
