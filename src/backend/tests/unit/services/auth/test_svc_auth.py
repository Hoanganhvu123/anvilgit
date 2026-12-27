"""Unit tests for AnvilGit `auth` service."""

from __future__ import annotations

from anvilgit_base.services.auth import AuthState, create_auth_service


def test_auth_lifecycle() -> None:
    service = create_auth_service()
    assert service.name == "auth"
    assert service.layer == "identity"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "auth"


def test_auth_state_transition() -> None:
    service = create_auth_service()
    target = AuthState.EXPIRED
    assert service.transition(target) is target
    assert service.current_state() is target
