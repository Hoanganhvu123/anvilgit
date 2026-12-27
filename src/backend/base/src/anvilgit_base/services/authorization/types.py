"""Domain value types for the AnvilGit authorization service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class AuthorizationState(str, Enum):
    """Canonical lifecycle states for authorization operations."""

    PENDING = "pending"
    ALLOWED = "allowed"
    DENIED = "denied"
    DELEGATED = "delegated"


SERVICE_CAPABILITIES: tuple[str, ...] = ("org_rbac", "repo_acl", "branch_scope")
SERVICE_METRICS: tuple[str, ...] = ("authz_allow", "authz_deny", "role_sync")


@dataclass(slots=True)
class AuthorizationSnapshot:
    """Point-in-time operational snapshot for authorization."""

    service: str = "authorization"
    layer: str = "identity"
    state: AuthorizationState = AuthorizationState.PENDING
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
