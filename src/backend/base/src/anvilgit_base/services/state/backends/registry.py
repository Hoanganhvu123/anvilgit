"""state.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StateBackendsRegistry:
    """Structured registry record for the state backends subsystem."""

    key: str = "state.backends.registry"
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


def build_state_backends_registry(**overrides: object) -> StateBackendsRegistry:
    """Build a StateBackendsRegistry instance with optional metadata overrides."""
    return StateBackendsRegistry(metadata=dict(overrides))
