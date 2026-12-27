"""Unit tests for AnvilGit `cache` service."""

from __future__ import annotations

from anvilgit_base.services.cache import CacheState, create_cache_service


def test_cache_lifecycle() -> None:
    service = create_cache_service()
    assert service.name == "cache"
    assert service.layer == "infra"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "cache"


def test_cache_state_transition() -> None:
    service = create_cache_service()
    target = CacheState.EVICTED
    assert service.transition(target) is target
    assert service.current_state() is target
