"""Settings and metrics tests for `cache` service."""

from __future__ import annotations

from anvilgit_base.services.cache.settings import CacheSettings
from anvilgit_base.services.cache.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_cache_settings_defaults() -> None:
    cfg = CacheSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 6379
    assert cfg.env_prefix == "ANVILGIT_CACHE_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
