"""Configuration model for the AnvilGit merge_queue service."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(slots=True)
class MergeQueueSettings:
    """Runtime settings for merge_queue (merge layer)."""

    enabled: bool = True
    default_port: int = 8930
    timeout_seconds: float = 15.0
    max_batch_size: int = 100
    env_prefix: str = "ANVILGIT_MERGE_QUEUE_"

    @classmethod
    def from_env(cls) -> MergeQueueSettings:
        prefix = "ANVILGIT_MERGE_QUEUE_"
        raw_enabled = os.environ.get(prefix + "ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(prefix + "TIMEOUT", "15.0").strip()
        raw_batch = os.environ.get(prefix + "MAX_BATCH", "100").strip()
        return cls(
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=max(0.5, float(raw_timeout)),
            max_batch_size=max(1, min(1000, int(raw_batch))),
        )
