"""Settings and metrics tests for `analytics` service."""

from __future__ import annotations

from anvilgit_base.services.analytics.settings import AnalyticsSettings
from anvilgit_base.services.analytics.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_analytics_settings_defaults() -> None:
    cfg = AnalyticsSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_ANALYTICS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
