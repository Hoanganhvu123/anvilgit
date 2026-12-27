"""Settings and metrics tests for `notifications` service."""

from __future__ import annotations

from anvilgit_base.services.notifications.settings import NotificationsSettings
from anvilgit_base.services.notifications.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_notifications_settings_defaults() -> None:
    cfg = NotificationsSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_NOTIFICATIONS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
