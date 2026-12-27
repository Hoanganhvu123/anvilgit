"""Smoke test for AnvilGit domain `serialization`."""

from __future__ import annotations

from anvilgit_base.serialization import SUBMODULES
from anvilgit_base.serialization.canonical.spec import run_serialization_canonical_spec


def test_serialization_submodules_and_spec() -> None:
    assert "canonical" in SUBMODULES
    res = run_serialization_canonical_spec({"repo": "core-forge"})
    assert res["module"] == "serialization.canonical.spec"
    assert res["input_keys"] == ["repo"]
