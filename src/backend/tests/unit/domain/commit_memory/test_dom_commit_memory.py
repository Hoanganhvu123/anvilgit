"""Smoke test for AnvilGit domain `commit_memory`."""

from __future__ import annotations

from anvilgit_base.commit_memory import SUBMODULES
from anvilgit_base.commit_memory.nodes.spec import run_commit_memory_nodes_spec


def test_commit_memory_submodules_and_spec() -> None:
    assert "nodes" in SUBMODULES
    res = run_commit_memory_nodes_spec({"repo": "core-forge"})
    assert res["module"] == "commit_memory.nodes.spec"
    assert res["input_keys"] == ["repo"]
