"""Unit tests for AnvilGit `state` service."""

from __future__ import annotations

from anvilgit_base.services.state import StateState, create_state_service


def test_state_lifecycle() -> None:
    service = create_state_service()
    assert service.name == "state"
    assert service.layer == "infra"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "state"


def test_state_state_transition() -> None:
    service = create_state_service()
    target = StateState.RELEASED
    assert service.transition(target) is target
    assert service.current_state() is target
