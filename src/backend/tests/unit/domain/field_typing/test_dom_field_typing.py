"""Smoke test for AnvilGit domain `field_typing`."""

from __future__ import annotations

from anvilgit_base.field_typing import SUBMODULES
from anvilgit_base.field_typing.git_refs.spec import run_field_typing_git_refs_spec


def test_field_typing_submodules_and_spec() -> None:
    assert "git_refs" in SUBMODULES
    res = run_field_typing_git_refs_spec({"repo": "core-forge"})
    assert res["module"] == "field_typing.git_refs.spec"
    assert res["input_keys"] == ["repo"]
