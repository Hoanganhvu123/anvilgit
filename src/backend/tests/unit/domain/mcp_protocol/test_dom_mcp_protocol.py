"""Smoke test for AnvilGit domain `mcp_protocol`."""

from __future__ import annotations

from anvilgit_base.mcp_protocol import SUBMODULES
from anvilgit_base.mcp_protocol.rpc.spec import run_mcp_protocol_rpc_spec


def test_mcp_protocol_submodules_and_spec() -> None:
    assert "rpc" in SUBMODULES
    res = run_mcp_protocol_rpc_spec({"repo": "core-forge"})
    assert res["module"] == "mcp_protocol.rpc.spec"
    assert res["input_keys"] == ["repo"]
