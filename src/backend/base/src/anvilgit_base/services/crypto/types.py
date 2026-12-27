"""Domain value types for the AnvilGit crypto service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class CryptoState(str, Enum):
    """Canonical lifecycle states for crypto operations."""

    UNVERIFIED = "unverified"
    SIGNED = "signed"
    VALID = "valid"
    INVALID = "invalid"


SERVICE_CAPABILITIES: tuple[str, ...] = ("hmac_sha256", "sha256_digest", "key_rotation")
SERVICE_METRICS: tuple[str, ...] = ("signs_done", "verify_ok", "verify_fail")


@dataclass(slots=True)
class CryptoSnapshot:
    """Point-in-time operational snapshot for crypto."""

    service: str = "crypto"
    layer: str = "security"
    state: CryptoState = CryptoState.UNVERIFIED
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
