"""Unit tests for AnvilGit `storage` service."""

from __future__ import annotations

from anvilgit_base.services.storage import StorageState, create_storage_service


def test_storage_lifecycle() -> None:
    service = create_storage_service()
    assert service.name == "storage"
    assert service.layer == "infra"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "storage"


def test_storage_state_transition() -> None:
    service = create_storage_service()
    target = StorageState.EXPIRED
    assert service.transition(target) is target
    assert service.current_state() is target
