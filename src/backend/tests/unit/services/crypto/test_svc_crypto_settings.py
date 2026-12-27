"""Settings and metrics tests for `crypto` service."""

from __future__ import annotations

from anvilgit_base.services.crypto.settings import CryptoSettings
from anvilgit_base.services.crypto.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_crypto_settings_defaults() -> None:
    cfg = CryptoSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_CRYPTO_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
