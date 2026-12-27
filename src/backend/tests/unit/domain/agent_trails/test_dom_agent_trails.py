"""Smoke test for AnvilGit domain `agent_trails`."""

from __future__ import annotations

from anvilgit_base.agent_trails import SUBMODULES
from anvilgit_base.agent_trails.rubrics.spec import run_agent_trails_rubrics_spec


def test_agent_trails_submodules_and_spec() -> None:
    assert "rubrics" in SUBMODULES
    res = run_agent_trails_rubrics_spec({"repo": "core-forge"})
    assert res["module"] == "agent_trails.rubrics.spec"
    assert res["input_keys"] == ["repo"]
