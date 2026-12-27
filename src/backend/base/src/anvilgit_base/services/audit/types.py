"""Domain value types for the AnvilGit audit service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class AuditState(str, Enum):
    """Canonical lifecycle states for audit operations."""

    PENDING = "pending"
    CHAINED = "chained"
    VERIFIED = "verified"
    CORRUPTED = "corrupted"


SERVICE_CAPABILITIES: tuple[str, ...] = ("sha256_chain", "append_only", "chain_verify")
SERVICE_METRICS: tuple[str, ...] = ("events_appended", "chain_checks", "tamper_alerts")


@dataclass(slots=True)
class AuditSnapshot:
    """Point-in-time operational snapshot for audit."""

    service: str = "audit"
    layer: str = "security"
    state: AuditState = AuditState.PENDING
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
