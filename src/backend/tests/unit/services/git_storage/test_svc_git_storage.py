"""Unit tests for AnvilGit `git_storage` service."""

from __future__ import annotations

from anvilgit_base.services.git_storage import GitStorageState, create_git_storage_service


def test_git_storage_lifecycle() -> None:
    service = create_git_storage_service()
    assert service.name == "git_storage"
    assert service.layer == "vcs"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "git_storage"


def test_git_storage_state_transition() -> None:
    service = create_git_storage_service()
    target = GitStorageState.READ_ONLY
    assert service.transition(target) is target
    assert service.current_state() is target
