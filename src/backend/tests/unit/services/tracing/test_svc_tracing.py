"""Unit tests for AnvilGit `tracing` service."""

from __future__ import annotations

from anvilgit_base.services.tracing import TracingState, create_tracing_service


def test_tracing_lifecycle() -> None:
    service = create_tracing_service()
    assert service.name == "tracing"
    assert service.layer == "obs"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "tracing"


def test_tracing_state_transition() -> None:
    service = create_tracing_service()
    target = TracingState.DROPPED
    assert service.transition(target) is target
    assert service.current_state() is target
