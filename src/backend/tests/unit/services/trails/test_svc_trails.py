"""Unit tests for AnvilGit `trails` service."""

from __future__ import annotations

from anvilgit_base.services.trails import TrailsState, create_trails_service


def test_trails_lifecycle() -> None:
    service = create_trails_service()
    assert service.name == "trails"
    assert service.layer == "review"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "trails"


def test_trails_state_transition() -> None:
    service = create_trails_service()
    target = TrailsState.MERGED
    assert service.transition(target) is target
    assert service.current_state() is target
