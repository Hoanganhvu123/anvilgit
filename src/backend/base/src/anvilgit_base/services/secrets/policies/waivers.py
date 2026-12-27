"""secrets.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SecretsPoliciesWaivers:
    """Structured waivers record for the secrets policies subsystem."""

    key: str = "secrets.policies.waivers"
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


def build_secrets_policies_waivers(**overrides: object) -> SecretsPoliciesWaivers:
    """Build a SecretsPoliciesWaivers instance with optional metadata overrides."""
    return SecretsPoliciesWaivers(metadata=dict(overrides))
