"""Service capability integration check for `secrets`."""

from __future__ import annotations

from anvilgit_base.services.secrets import create_secrets_service


def test_secrets_capabilities_and_metrics() -> None:
    svc = create_secrets_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "secret_reads"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
