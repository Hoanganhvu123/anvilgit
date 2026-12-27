"""Domain value types for the AnvilGit auth service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class AuthState(str, Enum):
    """Canonical lifecycle states for auth operations."""

    ANONYMOUS = "anonymous"
    AUTHENTICATED = "authenticated"
    REVOKED = "revoked"
    EXPIRED = "expired"


SERVICE_CAPABILITIES: tuple[str, ...] = ("jwt_hs256", "api_key_sha256", "jti_blacklist")
SERVICE_METRICS: tuple[str, ...] = ("login_ok", "token_revoked", "api_key_auth")


@dataclass(slots=True)
class AuthSnapshot:
    """Point-in-time operational snapshot for auth."""

    service: str = "auth"
    layer: str = "identity"
    state: AuthState = AuthState.ANONYMOUS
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
