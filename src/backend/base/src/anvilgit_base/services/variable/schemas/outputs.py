"""variable.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariableSchemasOutputs:
    """Structured outputs record for the variable schemas subsystem."""

    key: str = "variable.schemas.outputs"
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


def build_variable_schemas_outputs(**overrides: object) -> VariableSchemasOutputs:
    """Build a VariableSchemasOutputs instance with optional metadata overrides."""
    return VariableSchemasOutputs(metadata=dict(overrides))
