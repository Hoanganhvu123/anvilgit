"""Smoke test for AnvilGit domain `merge_engine`."""

from __future__ import annotations

from anvilgit_base.merge_engine import SUBMODULES
from anvilgit_base.merge_engine.batches.spec import run_merge_engine_batches_spec


def test_merge_engine_submodules_and_spec() -> None:
    assert "batches" in SUBMODULES
    res = run_merge_engine_batches_spec({"repo": "core-forge"})
    assert res["module"] == "merge_engine.batches.spec"
    assert res["input_keys"] == ["repo"]
