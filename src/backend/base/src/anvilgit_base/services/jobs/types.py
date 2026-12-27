"""Domain value types for the AnvilGit jobs service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class JobsState(str, Enum):
    """Canonical lifecycle states for jobs operations."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


SERVICE_CAPABILITIES: tuple[str, ...] = ("idempotent_key", "retry_backoff", "dead_letter")
SERVICE_METRICS: tuple[str, ...] = ("jobs_enqueued", "jobs_done", "dlq_size")


@dataclass(slots=True)
class JobsSnapshot:
    """Point-in-time operational snapshot for jobs."""

    service: str = "jobs"
    layer: str = "async"
    state: JobsState = JobsState.PENDING
    active_items: int = 0
    counters: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "service": self.service,
            "layer": self.layer,
            "state": self.state.value,
            "active_items": self.active_items,
            "counters": dict(self.counters),
        }
