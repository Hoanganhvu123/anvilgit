"""Settings and metrics tests for `variable` service."""

from __future__ import annotations

from anvilgit_base.services.variable.settings import VariableSettings
from anvilgit_base.services.variable.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_variable_settings_defaults() -> None:
    cfg = VariableSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_VARIABLE_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
