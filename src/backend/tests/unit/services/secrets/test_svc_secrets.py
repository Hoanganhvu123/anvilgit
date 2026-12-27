"""Unit tests for AnvilGit `secrets` service."""

from __future__ import annotations

from anvilgit_base.services.secrets import SecretsState, create_secrets_service


def test_secrets_lifecycle() -> None:
    service = create_secrets_service()
    assert service.name == "secrets"
    assert service.layer == "security"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "secrets"


def test_secrets_state_transition() -> None:
    service = create_secrets_service()
    target = SecretsState.REVOKED
    assert service.transition(target) is target
    assert service.current_state() is target
