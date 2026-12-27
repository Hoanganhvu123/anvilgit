"""policy.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PolicySchemasInputs:
    """Structured inputs record for the policy schemas subsystem."""

    key: str = "policy.schemas.inputs"
    layer: str = "security"
    active: bool = True
    tags: tuple[str, ...] = ("max_depth_5", "waiver_ttl", "protected_ref")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_policy_schemas_inputs(**overrides: object) -> PolicySchemasInputs:
    """Build a PolicySchemasInputs instance with optional metadata overrides."""
    return PolicySchemasInputs(metadata=dict(overrides))
