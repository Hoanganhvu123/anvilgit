"""Unit tests for AnvilGit `worktrees` service."""

from __future__ import annotations

from anvilgit_base.services.worktrees import WorktreesState, create_worktrees_service


def test_worktrees_lifecycle() -> None:
    service = create_worktrees_service()
    assert service.name == "worktrees"
    assert service.layer == "vcs"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "worktrees"


def test_worktrees_state_transition() -> None:
    service = create_worktrees_service()
    target = WorktreesState.PRUNED
    assert service.transition(target) is target
    assert service.current_state() is target
