"""variable.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariableHandlersDispatch:
    """Structured dispatch record for the variable handlers subsystem."""

    key: str = "variable.handlers.dispatch"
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


def build_variable_handlers_dispatch(**overrides: object) -> VariableHandlersDispatch:
    """Build a VariableHandlersDispatch instance with optional metadata overrides."""
    return VariableHandlersDispatch(metadata=dict(overrides))
