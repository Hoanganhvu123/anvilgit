"""Service capability integration check for `registry`."""

from __future__ import annotations

from anvilgit_base.services.registry import create_registry_service


def test_registry_capabilities_and_metrics() -> None:
    svc = create_registry_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "uploads"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
