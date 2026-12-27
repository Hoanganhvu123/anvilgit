"""Smoke test for AnvilGit domain `branch_protection`."""

from __future__ import annotations

from anvilgit_base.branch_protection import SUBMODULES
from anvilgit_base.branch_protection.patterns.spec import run_branch_protection_patterns_spec


def test_branch_protection_submodules_and_spec() -> None:
    assert "patterns" in SUBMODULES
    res = run_branch_protection_patterns_spec({"repo": "core-forge"})
    assert res["module"] == "branch_protection.patterns.spec"
    assert res["input_keys"] == ["repo"]
