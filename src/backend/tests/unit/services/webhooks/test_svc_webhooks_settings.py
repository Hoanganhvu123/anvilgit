"""Settings and metrics tests for `webhooks` service."""

from __future__ import annotations

from anvilgit_base.services.webhooks.settings import WebhooksSettings
from anvilgit_base.services.webhooks.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_webhooks_settings_defaults() -> None:
    cfg = WebhooksSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_WEBHOOKS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
