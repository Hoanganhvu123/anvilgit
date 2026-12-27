"""state.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StateSchemasOutputs:
    """Structured outputs record for the state schemas subsystem."""

    key: str = "state.schemas.outputs"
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


def build_state_schemas_outputs(**overrides: object) -> StateSchemasOutputs:
    """Build a StateSchemasOutputs instance with optional metadata overrides."""
    return StateSchemasOutputs(metadata=dict(overrides))
