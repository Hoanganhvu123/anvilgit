"""variable.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariableHandlersEvents:
    """Structured events record for the variable handlers subsystem."""

    key: str = "variable.handlers.events"
    layer: str = "infra"
    active: bool = True
    tags: tuple[str, ...] = ("env_merge", "prefix_guard", "freeze_tag")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_variable_handlers_events(**overrides: object) -> VariableHandlersEvents:
    """Build a VariableHandlersEvents instance with optional metadata overrides."""
    return VariableHandlersEvents(metadata=dict(overrides))
