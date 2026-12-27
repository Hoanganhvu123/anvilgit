"""Service capability integration check for `variable`."""

from __future__ import annotations

from anvilgit_base.services.variable import create_variable_service


def test_variable_capabilities_and_metrics() -> None:
    svc = create_variable_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "vars_resolved"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
