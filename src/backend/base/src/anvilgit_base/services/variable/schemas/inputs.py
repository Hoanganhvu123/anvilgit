"""variable.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariableSchemasInputs:
    """Structured inputs record for the variable schemas subsystem."""

    key: str = "variable.schemas.inputs"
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


def build_variable_schemas_inputs(**overrides: object) -> VariableSchemasInputs:
    """Build a VariableSchemasInputs instance with optional metadata overrides."""
    return VariableSchemasInputs(metadata=dict(overrides))
