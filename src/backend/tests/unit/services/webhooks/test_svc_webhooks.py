"""Unit tests for AnvilGit `webhooks` service."""

from __future__ import annotations

from anvilgit_base.services.webhooks import WebhooksState, create_webhooks_service


def test_webhooks_lifecycle() -> None:
    service = create_webhooks_service()
    assert service.name == "webhooks"
    assert service.layer == "integration"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "webhooks"


def test_webhooks_state_transition() -> None:
    service = create_webhooks_service()
    target = WebhooksState.DEAD_LETTER
    assert service.transition(target) is target
    assert service.current_state() is target
