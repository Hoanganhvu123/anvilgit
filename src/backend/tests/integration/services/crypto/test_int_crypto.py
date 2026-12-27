"""Service capability integration check for `crypto`."""

from __future__ import annotations

from anvilgit_base.services.crypto import create_crypto_service


def test_crypto_capabilities_and_metrics() -> None:
    svc = create_crypto_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "signs_done"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
