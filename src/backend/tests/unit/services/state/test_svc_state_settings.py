"""Settings and metrics tests for `state` service."""

from __future__ import annotations

from anvilgit_base.services.state.settings import StateSettings
from anvilgit_base.services.state.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_state_settings_defaults() -> None:
    cfg = StateSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_STATE_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
