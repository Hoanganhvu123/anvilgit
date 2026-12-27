"""Smoke test for AnvilGit domain `ci_dag`."""

from __future__ import annotations

from anvilgit_base.ci_dag import SUBMODULES
from anvilgit_base.ci_dag.compiler.spec import run_ci_dag_compiler_spec


def test_ci_dag_submodules_and_spec() -> None:
    assert "compiler" in SUBMODULES
    res = run_ci_dag_compiler_spec({"repo": "core-forge"})
    assert res["module"] == "ci_dag.compiler.spec"
    assert res["input_keys"] == ["repo"]
