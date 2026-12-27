"""Settings and metrics tests for `search` service."""

from __future__ import annotations

from anvilgit_base.services.search.settings import SearchSettings
from anvilgit_base.services.search.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_search_settings_defaults() -> None:
    cfg = SearchSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_SEARCH_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
