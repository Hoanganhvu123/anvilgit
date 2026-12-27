"""Service capability integration check for `auth`."""

from __future__ import annotations

from anvilgit_base.services.auth import create_auth_service


def test_auth_capabilities_and_metrics() -> None:
    svc = create_auth_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "login_ok"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
