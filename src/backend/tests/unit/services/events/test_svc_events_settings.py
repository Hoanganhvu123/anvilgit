"""Settings and metrics tests for `events` service."""

from __future__ import annotations

from anvilgit_base.services.events.settings import EventsSettings
from anvilgit_base.services.events.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_events_settings_defaults() -> None:
    cfg = EventsSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_EVENTS_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
