"""Smoke test for AnvilGit domain `processing`."""

from __future__ import annotations

from anvilgit_base.processing import SUBMODULES
from anvilgit_base.processing.diffs.spec import run_processing_diffs_spec


def test_processing_submodules_and_spec() -> None:
    assert "diffs" in SUBMODULES
    res = run_processing_diffs_spec({"repo": "core-forge"})
    assert res["module"] == "processing.diffs.spec"
    assert res["input_keys"] == ["repo"]
