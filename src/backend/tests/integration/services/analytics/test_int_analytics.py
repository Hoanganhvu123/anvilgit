"""Service capability integration check for `analytics`."""

from __future__ import annotations

from anvilgit_base.services.analytics import create_analytics_service


def test_analytics_capabilities_and_metrics() -> None:
    svc = create_analytics_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "rollups_built"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
