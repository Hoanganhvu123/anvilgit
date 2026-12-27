"""policy.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PolicySchemasOutputs:
    """Structured outputs record for the policy schemas subsystem."""

    key: str = "policy.schemas.outputs"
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


def build_policy_schemas_outputs(**overrides: object) -> PolicySchemasOutputs:
    """Build a PolicySchemasOutputs instance with optional metadata overrides."""
    return PolicySchemasOutputs(metadata=dict(overrides))
