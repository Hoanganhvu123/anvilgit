"""Settings and metrics tests for `mirrors` service."""

from __future__ import annotations

from anvilgit_base.services.mirrors.settings import MirrorsSettings
from anvilgit_base.services.mirrors.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_mirrors_settings_defaults() -> None:
    cfg = MirrorsSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_MIRRORS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
