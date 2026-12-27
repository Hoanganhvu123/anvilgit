"""Unit tests for AnvilGit `audit` service."""

from __future__ import annotations

from anvilgit_base.services.audit import AuditState, create_audit_service


def test_audit_lifecycle() -> None:
    service = create_audit_service()
    assert service.name == "audit"
    assert service.layer == "security"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "audit"


def test_audit_state_transition() -> None:
    service = create_audit_service()
    target = AuditState.CORRUPTED
    assert service.transition(target) is target
    assert service.current_state() is target
