"""Smoke test for AnvilGit domain `interface`."""

from __future__ import annotations

from anvilgit_base.interface import SUBMODULES
from anvilgit_base.interface.storage.spec import run_interface_storage_spec


def test_interface_submodules_and_spec() -> None:
    assert "storage" in SUBMODULES
    res = run_interface_storage_spec({"repo": "core-forge"})
    assert res["module"] == "interface.storage.spec"
    assert res["input_keys"] == ["repo"]
