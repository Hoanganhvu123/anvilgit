"""state.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StatePoliciesQuotas:
    """Structured quotas record for the state policies subsystem."""

    key: str = "state.policies.quotas"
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


def build_state_policies_quotas(**overrides: object) -> StatePoliciesQuotas:
    """Build a StatePoliciesQuotas instance with optional metadata overrides."""
    return StatePoliciesQuotas(metadata=dict(overrides))
