"""Settings and metrics tests for `tracing` service."""

from __future__ import annotations

from anvilgit_base.services.tracing.settings import TracingSettings
from anvilgit_base.services.tracing.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_tracing_settings_defaults() -> None:
    cfg = TracingSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 4317
    assert cfg.env_prefix == "ANVILGIT_TRACING_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
