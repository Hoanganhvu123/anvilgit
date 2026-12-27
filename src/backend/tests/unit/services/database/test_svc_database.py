"""Unit tests for AnvilGit `database` service."""

from __future__ import annotations

from anvilgit_base.services.database import DatabaseState, create_database_service


def test_database_lifecycle() -> None:
    service = create_database_service()
    assert service.name == "database"
    assert service.layer == "infra"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "database"


def test_database_state_transition() -> None:
    service = create_database_service()
    target = DatabaseState.ROLLED_BACK
    assert service.transition(target) is target
    assert service.current_state() is target
