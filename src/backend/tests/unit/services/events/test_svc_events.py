"""Unit tests for AnvilGit `events` service."""

from __future__ import annotations

from anvilgit_base.services.events import EventsState, create_events_service


def test_events_lifecycle() -> None:
    service = create_events_service()
    assert service.name == "events"
    assert service.layer == "async"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "events"


def test_events_state_transition() -> None:
    service = create_events_service()
    target = EventsState.FAILED
    assert service.transition(target) is target
    assert service.current_state() is target
