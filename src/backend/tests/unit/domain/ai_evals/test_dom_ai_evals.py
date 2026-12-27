"""Smoke test for AnvilGit domain `ai_evals`."""

from __future__ import annotations

from anvilgit_base.ai_evals import SUBMODULES
from anvilgit_base.ai_evals.scorers.spec import run_ai_evals_scorers_spec


def test_ai_evals_submodules_and_spec() -> None:
    assert "scorers" in SUBMODULES
    res = run_ai_evals_scorers_spec({"repo": "core-forge"})
    assert res["module"] == "ai_evals.scorers.spec"
    assert res["input_keys"] == ["repo"]
