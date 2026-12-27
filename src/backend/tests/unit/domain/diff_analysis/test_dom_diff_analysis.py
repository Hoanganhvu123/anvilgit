"""Smoke test for AnvilGit domain `diff_analysis`."""

from __future__ import annotations

from anvilgit_base.diff_analysis import SUBMODULES
from anvilgit_base.diff_analysis.hunks.spec import run_diff_analysis_hunks_spec


def test_diff_analysis_submodules_and_spec() -> None:
    assert "hunks" in SUBMODULES
    res = run_diff_analysis_hunks_spec({"repo": "core-forge"})
    assert res["module"] == "diff_analysis.hunks.spec"
    assert res["input_keys"] == ["repo"]
