"""Service capability integration check for `mcp_hub`."""

from __future__ import annotations

from anvilgit_base.services.mcp_hub import create_mcp_hub_service


def test_mcp_hub_capabilities_and_metrics() -> None:
    svc = create_mcp_hub_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "mcp_calls"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
