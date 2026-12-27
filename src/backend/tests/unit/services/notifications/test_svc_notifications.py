"""Unit tests for AnvilGit `notifications` service."""

from __future__ import annotations

from anvilgit_base.services.notifications import NotificationsState, create_notifications_service


def test_notifications_lifecycle() -> None:
    service = create_notifications_service()
    assert service.name == "notifications"
    assert service.layer == "integration"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "notifications"


def test_notifications_state_transition() -> None:
    service = create_notifications_service()
    target = NotificationsState.MUTED
    assert service.transition(target) is target
    assert service.current_state() is target
