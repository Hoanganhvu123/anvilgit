"""Settings and metrics tests for `storage` service."""

from __future__ import annotations

from anvilgit_base.services.storage.settings import StorageSettings
from anvilgit_base.services.storage.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_storage_settings_defaults() -> None:
    cfg = StorageSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 9000
    assert cfg.env_prefix == "ANVILGIT_STORAGE_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
