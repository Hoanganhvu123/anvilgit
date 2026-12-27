"""Service capability integration check for `telemetry`."""

from __future__ import annotations

from anvilgit_base.services.telemetry import create_telemetry_service


def test_telemetry_capabilities_and_metrics() -> None:
    svc = create_telemetry_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "samples_emitted"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
