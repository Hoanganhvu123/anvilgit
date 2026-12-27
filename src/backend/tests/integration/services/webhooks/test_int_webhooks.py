"""Service capability integration check for `webhooks`."""

from __future__ import annotations

from anvilgit_base.services.webhooks import create_webhooks_service


def test_webhooks_capabilities_and_metrics() -> None:
    svc = create_webhooks_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "deliveries_ok"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
