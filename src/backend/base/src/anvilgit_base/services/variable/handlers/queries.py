"""variable.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariableHandlersQueries:
    """Structured queries record for the variable handlers subsystem."""

    key: str = "variable.handlers.queries"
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


def build_variable_handlers_queries(**overrides: object) -> VariableHandlersQueries:
    """Build a VariableHandlersQueries instance with optional metadata overrides."""
    return VariableHandlersQueries(metadata=dict(overrides))
