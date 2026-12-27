"""Settings and metrics tests for `git_storage` service."""

from __future__ import annotations

from anvilgit_base.services.git_storage.settings import GitStorageSettings
from anvilgit_base.services.git_storage.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_git_storage_settings_defaults() -> None:
    cfg = GitStorageSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_GIT_STORAGE_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
