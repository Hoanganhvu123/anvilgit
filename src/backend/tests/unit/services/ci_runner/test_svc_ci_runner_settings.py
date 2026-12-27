"""Settings and metrics tests for `ci_runner` service."""

from __future__ import annotations

from anvilgit_base.services.ci_runner.settings import CiRunnerSettings
from anvilgit_base.services.ci_runner.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_ci_runner_settings_defaults() -> None:
    cfg = CiRunnerSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_CI_RUNNER_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
