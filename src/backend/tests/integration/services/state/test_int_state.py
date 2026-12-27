"""Service capability integration check for `state`."""

from __future__ import annotations

from anvilgit_base.services.state import create_state_service


def test_state_capabilities_and_metrics() -> None:
    svc = create_state_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "cas_ok"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
