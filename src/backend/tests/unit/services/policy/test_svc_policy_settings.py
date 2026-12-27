"""Settings and metrics tests for `policy` service."""

from __future__ import annotations

from anvilgit_base.services.policy.settings import PolicySettings
from anvilgit_base.services.policy.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_policy_settings_defaults() -> None:
    cfg = PolicySettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_POLICY_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
