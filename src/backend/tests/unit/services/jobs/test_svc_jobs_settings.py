"""Settings and metrics tests for `jobs` service."""

from __future__ import annotations

from anvilgit_base.services.jobs.settings import JobsSettings
from anvilgit_base.services.jobs.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_jobs_settings_defaults() -> None:
    cfg = JobsSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_JOBS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
