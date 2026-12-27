"""Settings and metrics tests for `memory_graph` service."""

from __future__ import annotations

from anvilgit_base.services.memory_graph.settings import MemoryGraphSettings
from anvilgit_base.services.memory_graph.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_memory_graph_settings_defaults() -> None:
    cfg = MemoryGraphSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_MEMORY_GRAPH_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
