"""Settings and metrics tests for `registry` service."""

from __future__ import annotations

from anvilgit_base.services.registry.settings import RegistrySettings
from anvilgit_base.services.registry.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_registry_settings_defaults() -> None:
    cfg = RegistrySettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_REGISTRY_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
