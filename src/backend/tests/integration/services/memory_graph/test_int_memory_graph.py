"""Service capability integration check for `memory_graph`."""

from __future__ import annotations

from anvilgit_base.services.memory_graph import create_memory_graph_service


def test_memory_graph_capabilities_and_metrics() -> None:
    svc = create_memory_graph_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "nodes_total"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
