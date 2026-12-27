"""Settings and metrics tests for `bisect` service."""

from __future__ import annotations

from anvilgit_base.services.bisect.settings import BisectSettings
from anvilgit_base.services.bisect.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_bisect_settings_defaults() -> None:
    cfg = BisectSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_BISECT_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
