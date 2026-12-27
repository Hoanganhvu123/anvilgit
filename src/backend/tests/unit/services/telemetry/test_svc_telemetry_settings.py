"""Settings and metrics tests for `telemetry` service."""

from __future__ import annotations

from anvilgit_base.services.telemetry.settings import TelemetrySettings
from anvilgit_base.services.telemetry.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_telemetry_settings_defaults() -> None:
    cfg = TelemetrySettings()
    assert cfg.enabled is True
    assert cfg.default_port == 9464
    assert cfg.env_prefix == "ANVILGIT_TELEMETRY_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
