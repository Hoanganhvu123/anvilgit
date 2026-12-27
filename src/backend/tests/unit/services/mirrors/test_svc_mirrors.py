"""Unit tests for AnvilGit `mirrors` service."""

from __future__ import annotations

from anvilgit_base.services.mirrors import MirrorsState, create_mirrors_service


def test_mirrors_lifecycle() -> None:
    service = create_mirrors_service()
    assert service.name == "mirrors"
    assert service.layer == "sync"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "mirrors"


def test_mirrors_state_transition() -> None:
    service = create_mirrors_service()
    target = MirrorsState.DIVERGED
    assert service.transition(target) is target
    assert service.current_state() is target
