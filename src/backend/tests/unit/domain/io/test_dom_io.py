"""Smoke test for AnvilGit domain `io`."""

from __future__ import annotations

from anvilgit_base.io import SUBMODULES
from anvilgit_base.io.streams.spec import run_io_streams_spec


def test_io_submodules_and_spec() -> None:
    assert "streams" in SUBMODULES
    res = run_io_streams_spec({"repo": "core-forge"})
    assert res["module"] == "io.streams.spec"
    assert res["input_keys"] == ["repo"]
