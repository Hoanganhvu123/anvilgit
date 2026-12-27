"""Smoke test for AnvilGit domain `registry_core`."""

from __future__ import annotations

from anvilgit_base.registry_core import SUBMODULES
from anvilgit_base.registry_core.pypi.spec import run_registry_core_pypi_spec


def test_registry_core_submodules_and_spec() -> None:
    assert "pypi" in SUBMODULES
    res = run_registry_core_pypi_spec({"repo": "core-forge"})
    assert res["module"] == "registry_core.pypi.spec"
    assert res["input_keys"] == ["repo"]
