"""Domain value types for the AnvilGit worktrees service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class WorktreesState(str, Enum):
    """Canonical lifecycle states for worktrees operations."""

    CREATING = "creating"
    ACTIVE = "active"
    LOCKED = "locked"
    STALE = "stale"
    PRUNED = "pruned"


SERVICE_CAPABILITIES: tuple[str, ...] = ("agent_lease", "conflict_probe", "auto_prune")
SERVICE_METRICS: tuple[str, ...] = ("active_trees", "locks_held", "pruned_count")


@dataclass(slots=True)
class WorktreesSnapshot:
    """Point-in-time operational snapshot for worktrees."""

    service: str = "worktrees"
    layer: str = "vcs"
    state: WorktreesState = WorktreesState.CREATING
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
