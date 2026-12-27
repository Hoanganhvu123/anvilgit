"""Service capability integration check for `events`."""

from __future__ import annotations

from anvilgit_base.services.events import create_events_service


def test_events_capabilities_and_metrics() -> None:
    svc = create_events_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "published"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
