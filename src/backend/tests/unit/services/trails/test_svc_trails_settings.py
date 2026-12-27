"""Settings and metrics tests for `trails` service."""

from __future__ import annotations

from anvilgit_base.services.trails.settings import TrailsSettings
from anvilgit_base.services.trails.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_trails_settings_defaults() -> None:
    cfg = TrailsSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_TRAILS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
