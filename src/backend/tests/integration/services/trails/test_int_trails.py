"""Service capability integration check for `trails`."""

from __future__ import annotations

from anvilgit_base.services.trails import create_trails_service


def test_trails_capabilities_and_metrics() -> None:
    svc = create_trails_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "trails_open"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
