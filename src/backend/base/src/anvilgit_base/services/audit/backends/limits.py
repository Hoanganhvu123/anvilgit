"""audit.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditBackendsLimits:
    """Structured limits record for the audit backends subsystem."""

    key: str = "audit.backends.limits"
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


def build_audit_backends_limits(**overrides: object) -> AuditBackendsLimits:
    """Build a AuditBackendsLimits instance with optional metadata overrides."""
    return AuditBackendsLimits(metadata=dict(overrides))
