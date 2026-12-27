"""audit.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditPoliciesGuards:
    """Structured guards record for the audit policies subsystem."""

    key: str = "audit.policies.guards"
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


def build_audit_policies_guards(**overrides: object) -> AuditPoliciesGuards:
    """Build a AuditPoliciesGuards instance with optional metadata overrides."""
    return AuditPoliciesGuards(metadata=dict(overrides))
