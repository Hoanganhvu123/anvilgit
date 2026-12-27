"""Settings and metrics tests for `auth` service."""

from __future__ import annotations

from anvilgit_base.services.auth.settings import AuthSettings
from anvilgit_base.services.auth.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_auth_settings_defaults() -> None:
    cfg = AuthSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_AUTH_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
