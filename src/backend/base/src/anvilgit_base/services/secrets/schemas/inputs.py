"""secrets.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SecretsSchemasInputs:
    """Structured inputs record for the secrets schemas subsystem."""

    key: str = "secrets.schemas.inputs"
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


def build_secrets_schemas_inputs(**overrides: object) -> SecretsSchemasInputs:
    """Build a SecretsSchemasInputs instance with optional metadata overrides."""
    return SecretsSchemasInputs(metadata=dict(overrides))
