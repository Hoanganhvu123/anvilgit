"""secrets.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SecretsPoliciesGuards:
    """Structured guards record for the secrets policies subsystem."""

    key: str = "secrets.policies.guards"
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


def build_secrets_policies_guards(**overrides: object) -> SecretsPoliciesGuards:
    """Build a SecretsPoliciesGuards instance with optional metadata overrides."""
    return SecretsPoliciesGuards(metadata=dict(overrides))
