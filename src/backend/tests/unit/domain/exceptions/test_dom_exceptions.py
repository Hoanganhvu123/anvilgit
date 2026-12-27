"""Smoke test for AnvilGit domain `exceptions`."""

from __future__ import annotations

from anvilgit_base.exceptions import SUBMODULES
from anvilgit_base.exceptions.vcs.spec import run_exceptions_vcs_spec


def test_exceptions_submodules_and_spec() -> None:
    assert "vcs" in SUBMODULES
    res = run_exceptions_vcs_spec({"repo": "core-forge"})
    assert res["module"] == "exceptions.vcs.spec"
    assert res["input_keys"] == ["repo"]
