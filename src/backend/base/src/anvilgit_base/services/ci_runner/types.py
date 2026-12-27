"""Domain value types for the AnvilGit ci_runner service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class CiRunnerState(str, Enum):
    """Canonical lifecycle states for ci_runner operations."""

    QUEUED = "queued"
    LEASED = "leased"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"


SERVICE_CAPABILITIES: tuple[str, ...] = ("stack_fast", "queue_full", "lease_renew")
SERVICE_METRICS: tuple[str, ...] = ("jobs_leased", "queue_wait_ms", "runner_idle")


@dataclass(slots=True)
class CiRunnerSnapshot:
    """Point-in-time operational snapshot for ci_runner."""

    service: str = "ci_runner"
    layer: str = "ci"
    state: CiRunnerState = CiRunnerState.QUEUED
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
