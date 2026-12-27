"""Smoke test for AnvilGit domain `bisect_engine`."""

from __future__ import annotations

from anvilgit_base.bisect_engine import SUBMODULES
from anvilgit_base.bisect_engine.splitters.spec import run_bisect_engine_splitters_spec


def test_bisect_engine_submodules_and_spec() -> None:
    assert "splitters" in SUBMODULES
    res = run_bisect_engine_splitters_spec({"repo": "core-forge"})
    assert res["module"] == "bisect_engine.splitters.spec"
    assert res["input_keys"] == ["repo"]
