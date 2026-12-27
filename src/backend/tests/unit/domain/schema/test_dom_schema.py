"""Smoke test for AnvilGit domain `schema`."""

from __future__ import annotations

from anvilgit_base.schema import SUBMODULES
from anvilgit_base.schema.repos.spec import run_schema_repos_spec


def test_schema_submodules_and_spec() -> None:
    assert "repos" in SUBMODULES
    res = run_schema_repos_spec({"repo": "core-forge"})
    assert res["module"] == "schema.repos.spec"
    assert res["input_keys"] == ["repo"]
