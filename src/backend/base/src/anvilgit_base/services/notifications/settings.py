"""Configuration model for the AnvilGit notifications service."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(slots=True)
class NotificationsSettings:
    """Runtime settings for notifications (integration layer)."""

    enabled: bool = True
    default_port: int = 8930
    timeout_seconds: float = 15.0
    max_batch_size: int = 100
    env_prefix: str = "ANVILGIT_NOTIFICATIONS_"

    @classmethod
    def from_env(cls) -> NotificationsSettings:
        prefix = "ANVILGIT_NOTIFICATIONS_"
        raw_enabled = os.environ.get(prefix + "ENABLED", "true").strip().lower()
        raw_timeout = os.environ.get(prefix + "TIMEOUT", "15.0").strip()
        raw_batch = os.environ.get(prefix + "MAX_BATCH", "100").strip()
        return cls(
            enabled=raw_enabled not in {"0", "false", "no", "off"},
            timeout_seconds=max(0.5, float(raw_timeout)),
            max_batch_size=max(1, min(1000, int(raw_batch))),
        )
