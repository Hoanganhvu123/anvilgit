"""Settings and metrics tests for `database` service."""

from __future__ import annotations

from anvilgit_base.services.database.settings import DatabaseSettings
from anvilgit_base.services.database.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_database_settings_defaults() -> None:
    cfg = DatabaseSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 5432
    assert cfg.env_prefix == "ANVILGIT_DATABASE_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
