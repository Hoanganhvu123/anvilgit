"""Service capability integration check for `socket`."""

from __future__ import annotations

from anvilgit_base.services.socket import create_socket_service


def test_socket_capabilities_and_metrics() -> None:
    svc = create_socket_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "connections"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
