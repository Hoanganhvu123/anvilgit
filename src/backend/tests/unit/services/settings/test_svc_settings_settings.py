"""Settings and metrics tests for `settings` service."""

from __future__ import annotations

from anvilgit_base.services.settings.settings import SettingsSettings
from anvilgit_base.services.settings.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_settings_settings_defaults() -> None:
    cfg = SettingsSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_SETTINGS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
