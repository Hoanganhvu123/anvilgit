"""variable.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariableHandlersErrors:
    """Structured errors record for the variable handlers subsystem."""

    key: str = "variable.handlers.errors"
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


def build_variable_handlers_errors(**overrides: object) -> VariableHandlersErrors:
    """Build a VariableHandlersErrors instance with optional metadata overrides."""
    return VariableHandlersErrors(metadata=dict(overrides))
