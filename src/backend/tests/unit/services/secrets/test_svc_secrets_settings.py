"""Settings and metrics tests for `secrets` service."""

from __future__ import annotations

from anvilgit_base.services.secrets.settings import SecretsSettings
from anvilgit_base.services.secrets.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_secrets_settings_defaults() -> None:
    cfg = SecretsSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_SECRETS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
