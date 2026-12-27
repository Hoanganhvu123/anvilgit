"""Unit tests for AnvilGit `memory_graph` service."""

from __future__ import annotations

from anvilgit_base.services.memory_graph import MemoryGraphState, create_memory_graph_service


def test_memory_graph_lifecycle() -> None:
    service = create_memory_graph_service()
    assert service.name == "memory_graph"
    assert service.layer == "agent"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "memory_graph"


def test_memory_graph_state_transition() -> None:
    service = create_memory_graph_service()
    target = MemoryGraphState.ARCHIVED
    assert service.transition(target) is target
    assert service.current_state() is target
