"""Domain value types for the AnvilGit git_storage service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class GitStorageState(str, Enum):
    """Canonical lifecycle states for git_storage operations."""

    PROVISIONING = "provisioning"
    READY = "ready"
    PACKING = "packing"
    READ_ONLY = "read_only"


SERVICE_CAPABILITIES: tuple[str, ...] = ("bare_layout", "pack_gc", "quota_guard")
SERVICE_METRICS: tuple[str, ...] = ("repo_bytes", "pack_count", "gc_runs")


@dataclass(slots=True)
class GitStorageSnapshot:
    """Point-in-time operational snapshot for git_storage."""

    service: str = "git_storage"
    layer: str = "vcs"
    state: GitStorageState = GitStorageState.PROVISIONING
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
