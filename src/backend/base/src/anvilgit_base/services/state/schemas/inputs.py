"""state.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StateSchemasInputs:
    """Structured inputs record for the state schemas subsystem."""

    key: str = "state.schemas.inputs"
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


def build_state_schemas_inputs(**overrides: object) -> StateSchemasInputs:
    """Build a StateSchemasInputs instance with optional metadata overrides."""
    return StateSchemasInputs(metadata=dict(overrides))
