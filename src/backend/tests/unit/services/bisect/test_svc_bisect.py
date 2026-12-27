"""Unit tests for AnvilGit `bisect` service."""

from __future__ import annotations

from anvilgit_base.services.bisect import BisectState, create_bisect_service


def test_bisect_lifecycle() -> None:
    service = create_bisect_service()
    assert service.name == "bisect"
    assert service.layer == "merge"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "bisect"


def test_bisect_state_transition() -> None:
    service = create_bisect_service()
    target = BisectState.INCONCLUSIVE
    assert service.transition(target) is target
    assert service.current_state() is target
