"""state.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StateHandlersQueries:
    """Structured queries record for the state handlers subsystem."""

    key: str = "state.handlers.queries"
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


def build_state_handlers_queries(**overrides: object) -> StateHandlersQueries:
    """Build a StateHandlersQueries instance with optional metadata overrides."""
    return StateHandlersQueries(metadata=dict(overrides))
