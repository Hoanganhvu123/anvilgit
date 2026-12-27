"""Settings and metrics tests for `authorization` service."""

from __future__ import annotations

from anvilgit_base.services.authorization.settings import AuthorizationSettings
from anvilgit_base.services.authorization.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_authorization_settings_defaults() -> None:
    cfg = AuthorizationSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_AUTHORIZATION_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
