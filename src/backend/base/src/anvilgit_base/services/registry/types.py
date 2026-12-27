"""Domain value types for the AnvilGit registry service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class RegistryState(str, Enum):
    """Canonical lifecycle states for registry operations."""

    STAGING = "staging"
    VERIFIED = "verified"
    PUBLISHED = "published"
    YANKED = "yanked"


SERVICE_CAPABILITIES: tuple[str, ...] = ("pypi_simple", "npm_tarball", "oci_manifest")
SERVICE_METRICS: tuple[str, ...] = ("uploads", "downloads", "verify_fail")


@dataclass(slots=True)
class RegistrySnapshot:
    """Point-in-time operational snapshot for registry."""

    service: str = "registry"
    layer: str = "artifacts"
    state: RegistryState = RegistryState.STAGING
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
