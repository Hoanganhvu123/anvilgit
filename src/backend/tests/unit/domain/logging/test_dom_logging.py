"""Smoke test for AnvilGit domain `logging`."""

from __future__ import annotations

from anvilgit_base.logging import SUBMODULES
from anvilgit_base.logging.formatters.spec import run_logging_formatters_spec


def test_logging_submodules_and_spec() -> None:
    assert "formatters" in SUBMODULES
    res = run_logging_formatters_spec({"repo": "core-forge"})
    assert res["module"] == "logging.formatters.spec"
    assert res["input_keys"] == ["repo"]
