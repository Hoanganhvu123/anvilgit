"""Unit tests for AnvilGit `crypto` service."""

from __future__ import annotations

from anvilgit_base.services.crypto import CryptoState, create_crypto_service


def test_crypto_lifecycle() -> None:
    service = create_crypto_service()
    assert service.name == "crypto"
    assert service.layer == "security"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "crypto"


def test_crypto_state_transition() -> None:
    service = create_crypto_service()
    target = CryptoState.INVALID
    assert service.transition(target) is target
    assert service.current_state() is target
