"""Service capability integration check for `merge_queue`."""

from __future__ import annotations

from anvilgit_base.services.merge_queue import create_merge_queue_service


def test_merge_queue_capabilities_and_metrics() -> None:
    svc = create_merge_queue_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "queue_depth"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
