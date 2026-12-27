"""Smoke test for AnvilGit domain `locales`."""

from __future__ import annotations

from anvilgit_base.locales import SUBMODULES
from anvilgit_base.locales.en_core.spec import run_locales_en_core_spec


def test_locales_submodules_and_spec() -> None:
    assert "en_core" in SUBMODULES
    res = run_locales_en_core_spec({"repo": "core-forge"})
    assert res["module"] == "locales.en_core.spec"
    assert res["input_keys"] == ["repo"]
