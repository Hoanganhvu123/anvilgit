"""Domain value types for the AnvilGit mirrors service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class MirrorsState(str, Enum):
    """Canonical lifecycle states for mirrors operations."""

    IDLE = "idle"
    FETCHING = "fetching"
    PUSHING = "pushing"
    SYNCED = "synced"
    DIVERGED = "diverged"


SERVICE_CAPABILITIES: tuple[str, ...] = ("pull_mirror", "push_mirror", "ref_filter")
SERVICE_METRICS: tuple[str, ...] = ("mirror_syncs", "drift_refs", "sync_errors")


@dataclass(slots=True)
class MirrorsSnapshot:
    """Point-in-time operational snapshot for mirrors."""

    service: str = "mirrors"
    layer: str = "sync"
    state: MirrorsState = MirrorsState.IDLE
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
