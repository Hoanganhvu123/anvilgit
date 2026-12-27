"""Service capability integration check for `billing_quota`."""

from __future__ import annotations

from anvilgit_base.services.billing_quota import create_billing_quota_service


def test_billing_quota_capabilities_and_metrics() -> None:
    svc = create_billing_quota_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "quota_checks"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
