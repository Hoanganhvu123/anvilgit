"""Tests for AnvilGit StepFlow DAG, steps, evaluators, and executor modules."""

from __future__ import annotations

import pathlib
import sys

import pytest

SRC_DIR = pathlib.Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from anvilgit_stepflow.dag.engine import topological_layers  # noqa: E402
from anvilgit_stepflow.evaluators.trail_rubric import EvaluatorsTrailRubric  # noqa: E402
from anvilgit_stepflow.executor.runner import ExecutorRunner  # noqa: E402
from anvilgit_stepflow.steps.ast_slop import StepsAstSlop  # noqa: E402


def test_topological_layers_orders_and_detects_cycles() -> None:
    layers = topological_layers(
        ["diff", "ast", "tamper", "gate"],
        [("diff", "ast"), ("diff", "tamper"), ("ast", "gate"), ("tamper", "gate")],
    )
    assert layers == [["diff"], ["ast", "tamper"], ["gate"]]

    with pytest.raises(ValueError, match="Cycle"):
        topological_layers(["a", "b"], [("a", "b"), ("b", "a")])


def test_step_evaluator_executor_smoke() -> None:
    assert StepsAstSlop().run({"trail_id": "t-1"})["status"] == "ok"
    assert EvaluatorsTrailRubric().run({"score": 92})["status"] == "ok"
    assert ExecutorRunner().run({"dry_run": True})["status"] == "ok"
