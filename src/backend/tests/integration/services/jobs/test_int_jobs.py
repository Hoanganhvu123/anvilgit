"""Service capability integration check for `jobs`."""

from __future__ import annotations

from anvilgit_base.services.jobs import create_jobs_service


def test_jobs_capabilities_and_metrics() -> None:
    svc = create_jobs_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "jobs_enqueued"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
