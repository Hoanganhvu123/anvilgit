"""Unit tests for AnvilGit `authorization` service."""

from __future__ import annotations

from anvilgit_base.services.authorization import AuthorizationState, create_authorization_service


def test_authorization_lifecycle() -> None:
    service = create_authorization_service()
    assert service.name == "authorization"
    assert service.layer == "identity"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "authorization"


def test_authorization_state_transition() -> None:
    service = create_authorization_service()
    target = AuthorizationState.DELEGATED
    assert service.transition(target) is target
    assert service.current_state() is target
