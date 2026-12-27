"""state.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StateHandlersDispatch:
    """Structured dispatch record for the state handlers subsystem."""

    key: str = "state.handlers.dispatch"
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


def build_state_handlers_dispatch(**overrides: object) -> StateHandlersDispatch:
    """Build a StateHandlersDispatch instance with optional metadata overrides."""
    return StateHandlersDispatch(metadata=dict(overrides))
