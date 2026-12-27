"""Unit tests for AnvilGit `policy` service."""

from __future__ import annotations

from anvilgit_base.services.policy import PolicyState, create_policy_service


def test_policy_lifecycle() -> None:
    service = create_policy_service()
    assert service.name == "policy"
    assert service.layer == "security"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "policy"


def test_policy_state_transition() -> None:
    service = create_policy_service()
    target = PolicyState.EXPIRED
    assert service.transition(target) is target
    assert service.current_state() is target
