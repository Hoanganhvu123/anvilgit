"""Domain value types for the AnvilGit secrets service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SecretsState(str, Enum):
    """Canonical lifecycle states for secrets operations."""

    ACTIVE = "active"
    ROTATING = "rotating"
    DEPRECATED = "deprecated"
    REVOKED = "revoked"


SERVICE_CAPABILITIES: tuple[str, ...] = ("envelope_ref", "entropy_scan", "scope_mask")
SERVICE_METRICS: tuple[str, ...] = ("secret_reads", "leaks_blocked", "rotations")


@dataclass(slots=True)
class SecretsSnapshot:
    """Point-in-time operational snapshot for secrets."""

    service: str = "secrets"
    layer: str = "security"
    state: SecretsState = SecretsState.ACTIVE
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
