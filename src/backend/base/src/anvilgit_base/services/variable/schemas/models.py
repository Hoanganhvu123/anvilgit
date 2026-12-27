"""variable.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariableSchemasModels:
    """Structured models record for the variable schemas subsystem."""

    key: str = "variable.schemas.models"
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


def build_variable_schemas_models(**overrides: object) -> VariableSchemasModels:
    """Build a VariableSchemasModels instance with optional metadata overrides."""
    return VariableSchemasModels(metadata=dict(overrides))
