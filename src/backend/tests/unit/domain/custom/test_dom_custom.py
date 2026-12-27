"""Smoke test for AnvilGit domain `custom`."""

from __future__ import annotations

from anvilgit_base.custom import SUBMODULES
from anvilgit_base.custom.specs.spec import run_custom_specs_spec


def test_custom_submodules_and_spec() -> None:
    assert "specs" in SUBMODULES
    res = run_custom_specs_spec({"repo": "core-forge"})
    assert res["module"] == "custom.specs.spec"
    assert res["input_keys"] == ["repo"]
