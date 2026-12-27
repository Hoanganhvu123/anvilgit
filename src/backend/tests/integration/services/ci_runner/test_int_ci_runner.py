"""Service capability integration check for `ci_runner`."""

from __future__ import annotations

from anvilgit_base.services.ci_runner import create_ci_runner_service


def test_ci_runner_capabilities_and_metrics() -> None:
    svc = create_ci_runner_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "jobs_leased"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
