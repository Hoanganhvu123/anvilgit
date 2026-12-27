"""Settings and metrics tests for `plugins` service."""

from __future__ import annotations

from anvilgit_base.services.plugins.settings import PluginsSettings
from anvilgit_base.services.plugins.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_plugins_settings_defaults() -> None:
    cfg = PluginsSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_PLUGINS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
