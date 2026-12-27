"""state.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StateBackendsHealth:
    """Structured health record for the state backends subsystem."""

    key: str = "state.backends.health"
    layer: str = "infra"
    active: bool = True
    tags: tuple[str, ...] = ("cas_version", "ttl_lease", "fencing_token")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_state_backends_health(**overrides: object) -> StateBackendsHealth:
    """Build a StateBackendsHealth instance with optional metadata overrides."""
    return StateBackendsHealth(metadata=dict(overrides))
