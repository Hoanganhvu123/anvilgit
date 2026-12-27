"""Service capability integration check for `notifications`."""

from __future__ import annotations

from anvilgit_base.services.notifications import create_notifications_service


def test_notifications_capabilities_and_metrics() -> None:
    svc = create_notifications_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "sent_ok"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
