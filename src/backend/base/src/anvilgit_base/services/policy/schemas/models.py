"""policy.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PolicySchemasModels:
    """Structured models record for the policy schemas subsystem."""

    key: str = "policy.schemas.models"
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


def build_policy_schemas_models(**overrides: object) -> PolicySchemasModels:
    """Build a PolicySchemasModels instance with optional metadata overrides."""
    return PolicySchemasModels(metadata=dict(overrides))
