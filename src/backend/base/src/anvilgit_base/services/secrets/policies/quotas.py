"""secrets.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SecretsPoliciesQuotas:
    """Structured quotas record for the secrets policies subsystem."""

    key: str = "secrets.policies.quotas"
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


def build_secrets_policies_quotas(**overrides: object) -> SecretsPoliciesQuotas:
    """Build a SecretsPoliciesQuotas instance with optional metadata overrides."""
    return SecretsPoliciesQuotas(metadata=dict(overrides))
