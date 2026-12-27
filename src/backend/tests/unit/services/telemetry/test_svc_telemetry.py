"""Unit tests for AnvilGit `telemetry` service."""

from __future__ import annotations

from anvilgit_base.services.telemetry import TelemetryState, create_telemetry_service


def test_telemetry_lifecycle() -> None:
    service = create_telemetry_service()
    assert service.name == "telemetry"
    assert service.layer == "obs"
    item = service.register_item("item-1", {"source": "anvilgit-unit"})
    assert item["id"] == "item-1"
    assert service.get_item("item-1") is not None
    snap = service.snapshot()
    assert snap.active_items == 1
    assert snap.to_dict()["service"] == "telemetry"


def test_telemetry_state_transition() -> None:
    service = create_telemetry_service()
    target = TelemetryState.PAUSED
    assert service.transition(target) is target
    assert service.current_state() is target
