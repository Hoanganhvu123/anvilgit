"""Unit tests for AnvilGit `search` service."""

from __future__ import annotations

from anvilgit_base.services.search import SearchState, create_search_service


def test_search_lifecycle() -> None:
    service = create_search_service()
    assert service.name == "search"
    assert service.layer == "discovery"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "search"


def test_search_state_transition() -> None:
    service = create_search_service()
    target = SearchState.COMPACTING
    assert service.transition(target) is target
    assert service.current_state() is target
