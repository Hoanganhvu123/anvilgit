"""Domain value types for the AnvilGit database service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class DatabaseState(str, Enum):
    """Canonical lifecycle states for database operations."""

    IDLE = "idle"
    ACTIVE = "active"
    COMMITTED = "committed"
    ROLLED_BACK = "rolled_back"


SERVICE_CAPABILITIES: tuple[str, ...] = ("sqlite_wal", "postgres_async", "savepoint")
SERVICE_METRICS: tuple[str, ...] = ("query_ms", "pool_checked_out", "tx_retry")


@dataclass(slots=True)
class DatabaseSnapshot:
    """Point-in-time operational snapshot for database."""

    service: str = "database"
    layer: str = "infra"
    state: DatabaseState = DatabaseState.IDLE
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
