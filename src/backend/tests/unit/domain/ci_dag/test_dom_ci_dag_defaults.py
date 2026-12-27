"""Defaults JSON validation for domain `ci_dag`."""

from __future__ import annotations

import json
from pathlib import Path


def test_ci_dag_defaults_json() -> None:
    base = Path(__file__).resolve().parents[4] / "base" / "src" / "anvilgit_base" / "ci_dag"
    data = json.loads((base / "compiler" / "defaults.json").read_text(encoding="utf-8"))
    assert data["domain"] == "ci_dag"
    assert data["enabled"] is True
