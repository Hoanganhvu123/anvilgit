"""Unit tests for AnvilGit `analytics` service."""

from __future__ import annotations

from anvilgit_base.services.analytics import AnalyticsState, create_analytics_service


def test_analytics_lifecycle() -> None:
    service = create_analytics_service()
    assert service.name == "analytics"
    assert service.layer == "review"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "analytics"


def test_analytics_state_transition() -> None:
    service = create_analytics_service()
    target = AnalyticsState.MATERIALIZED
    assert service.transition(target) is target
    assert service.current_state() is target
