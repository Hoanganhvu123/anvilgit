"""Service capability integration check for `git_storage`."""

from __future__ import annotations

from anvilgit_base.services.git_storage import create_git_storage_service


def test_git_storage_capabilities_and_metrics() -> None:
    svc = create_git_storage_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "repo_bytes"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
