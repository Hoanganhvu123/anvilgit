"""state.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StateBackendsAdapter:
    """Structured adapter record for the state backends subsystem."""

    key: str = "state.backends.adapter"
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


def build_state_backends_adapter(**overrides: object) -> StateBackendsAdapter:
    """Build a StateBackendsAdapter instance with optional metadata overrides."""
    return StateBackendsAdapter(metadata=dict(overrides))
