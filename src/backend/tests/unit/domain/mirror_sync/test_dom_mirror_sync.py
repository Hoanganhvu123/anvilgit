"""Smoke test for AnvilGit domain `mirror_sync`."""

from __future__ import annotations

from anvilgit_base.mirror_sync import SUBMODULES
from anvilgit_base.mirror_sync.discovery.spec import run_mirror_sync_discovery_spec


def test_mirror_sync_submodules_and_spec() -> None:
    assert "discovery" in SUBMODULES
    res = run_mirror_sync_discovery_spec({"repo": "core-forge"})
    assert res["module"] == "mirror_sync.discovery.spec"
    assert res["input_keys"] == ["repo"]
