"""Smoke test for AnvilGit domain `load`."""

from __future__ import annotations

from anvilgit_base.load import SUBMODULES
from anvilgit_base.load.yaml_spec.spec import run_load_yaml_spec_spec


def test_load_submodules_and_spec() -> None:
    assert "yaml_spec" in SUBMODULES
    res = run_load_yaml_spec_spec({"repo": "core-forge"})
    assert res["module"] == "load.yaml_spec.spec"
    assert res["input_keys"] == ["repo"]
