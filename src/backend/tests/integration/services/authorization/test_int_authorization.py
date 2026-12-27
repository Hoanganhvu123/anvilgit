"""Service capability integration check for `authorization`."""

from __future__ import annotations

from anvilgit_base.services.authorization import create_authorization_service


def test_authorization_capabilities_and_metrics() -> None:
    svc = create_authorization_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "authz_allow"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
