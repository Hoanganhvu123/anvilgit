"""Smoke test for AnvilGit domain `inputs`."""

from __future__ import annotations

from anvilgit_base.inputs import SUBMODULES
from anvilgit_base.inputs.text.spec import run_inputs_text_spec


def test_inputs_submodules_and_spec() -> None:
    assert "text" in SUBMODULES
    res = run_inputs_text_spec({"repo": "core-forge"})
    assert res["module"] == "inputs.text.spec"
    assert res["input_keys"] == ["repo"]
