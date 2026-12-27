"""audit.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditPoliciesWaivers:
    """Structured waivers record for the audit policies subsystem."""

    key: str = "audit.policies.waivers"
    layer: str = "security"
    active: bool = True
    tags: tuple[str, ...] = ("sha256_chain", "append_only", "chain_verify")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_audit_policies_waivers(**overrides: object) -> AuditPoliciesWaivers:
    """Build a AuditPoliciesWaivers instance with optional metadata overrides."""
    return AuditPoliciesWaivers(metadata=dict(overrides))
