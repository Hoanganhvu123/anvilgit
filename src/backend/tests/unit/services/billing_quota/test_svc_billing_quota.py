"""Unit tests for AnvilGit `billing_quota` service."""

from __future__ import annotations

from anvilgit_base.services.billing_quota import BillingQuotaState, create_billing_quota_service


def test_billing_quota_lifecycle() -> None:
    service = create_billing_quota_service()
    assert service.name == "billing_quota"
    assert service.layer == "infra"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "billing_quota"


def test_billing_quota_state_transition() -> None:
    service = create_billing_quota_service()
    target = BillingQuotaState.BLOCKED
    assert service.transition(target) is target
    assert service.current_state() is target
