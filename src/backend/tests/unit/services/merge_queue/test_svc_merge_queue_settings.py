"""Settings and metrics tests for `merge_queue` service."""

from __future__ import annotations

from anvilgit_base.services.merge_queue.settings import MergeQueueSettings
from anvilgit_base.services.merge_queue.types import SERVICE_CAPABILITIES, SERVICE_METRICS


def test_merge_queue_settings_defaults() -> None:
    cfg = MergeQueueSettings()
    assert cfg.enabled is True
    assert cfg.default_port == 8930
    assert cfg.env_prefix == "ANVILGIT_MERGE_QUEUE_"
    assert len(SERVICE_CAPABILITIES) >= 1
    assert len(SERVICE_METRICS) >= 1
