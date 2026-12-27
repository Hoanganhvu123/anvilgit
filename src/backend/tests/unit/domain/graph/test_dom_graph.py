"""Smoke test for AnvilGit domain `graph`."""

from __future__ import annotations

from anvilgit_base.graph import SUBMODULES
from anvilgit_base.graph.nodes.spec import run_graph_nodes_spec


def test_graph_submodules_and_spec() -> None:
    assert "nodes" in SUBMODULES
    res = run_graph_nodes_spec({"repo": "core-forge"})
    assert res["module"] == "graph.nodes.spec"
    assert res["input_keys"] == ["repo"]
