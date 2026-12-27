"""Unit tests for AnvilGit `merge_queue` service."""

from __future__ import annotations

from anvilgit_base.services.merge_queue import MergeQueueState, create_merge_queue_service


def test_merge_queue_lifecycle() -> None:
    service = create_merge_queue_service()
    assert service.name == "merge_queue"
    assert service.layer == "merge"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "merge_queue"


def test_merge_queue_state_transition() -> None:
    service = create_merge_queue_service()
    target = MergeQueueState.EJECTED
    assert service.transition(target) is target
    assert service.current_state() is target
