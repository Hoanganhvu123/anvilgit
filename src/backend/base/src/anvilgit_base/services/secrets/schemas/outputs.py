"""secrets.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SecretsSchemasOutputs:
    """Structured outputs record for the secrets schemas subsystem."""

    key: str = "secrets.schemas.outputs"
    layer: str = "security"
    active: bool = True
    tags: tuple[str, ...] = ("envelope_ref", "entropy_scan", "scope_mask")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_secrets_schemas_outputs(**overrides: object) -> SecretsSchemasOutputs:
    """Build a SecretsSchemasOutputs instance with optional metadata overrides."""
    return SecretsSchemasOutputs(metadata=dict(overrides))
