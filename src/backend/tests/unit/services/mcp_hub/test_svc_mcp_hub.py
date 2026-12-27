"""Unit tests for AnvilGit `mcp_hub` service."""

from __future__ import annotations

from anvilgit_base.services.mcp_hub import McpHubState, create_mcp_hub_service


def test_mcp_hub_lifecycle() -> None:
    service = create_mcp_hub_service()
    assert service.name == "mcp_hub"
    assert service.layer == "agent"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "mcp_hub"


def test_mcp_hub_state_transition() -> None:
    service = create_mcp_hub_service()
    target = McpHubState.REJECTED
    assert service.transition(target) is target
    assert service.current_state() is target
