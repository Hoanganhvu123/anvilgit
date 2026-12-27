"""Service capability integration check for `worktrees`."""

from __future__ import annotations

from anvilgit_base.services.worktrees import create_worktrees_service


def test_worktrees_capabilities_and_metrics() -> None:
    svc = create_worktrees_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "active_trees"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
