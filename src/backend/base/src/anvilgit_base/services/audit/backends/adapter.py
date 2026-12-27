"""audit.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditBackendsAdapter:
    """Structured adapter record for the audit backends subsystem."""

    key: str = "audit.backends.adapter"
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


def build_audit_backends_adapter(**overrides: object) -> AuditBackendsAdapter:
    """Build a AuditBackendsAdapter instance with optional metadata overrides."""
    return AuditBackendsAdapter(metadata=dict(overrides))
