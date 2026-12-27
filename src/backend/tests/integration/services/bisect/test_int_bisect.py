"""Service capability integration check for `bisect`."""

from __future__ import annotations

from anvilgit_base.services.bisect import create_bisect_service


def test_bisect_capabilities_and_metrics() -> None:
    svc = create_bisect_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "bisect_runs"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
