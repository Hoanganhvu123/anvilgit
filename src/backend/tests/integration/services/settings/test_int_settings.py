"""Service capability integration check for `settings`."""

from __future__ import annotations

from anvilgit_base.services.settings import create_settings_service


def test_settings_capabilities_and_metrics() -> None:
    svc = create_settings_service(timeout_seconds=5.0)
    caps = svc.capabilities()
    assert len(caps) == 3
    first_metric = "overrides_active"
    assert svc.record_metric(first_metric, 3) == 3
    assert svc.snapshot().counters[first_metric] == 3
