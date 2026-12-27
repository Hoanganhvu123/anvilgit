"""audit.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditBackendsRegistry:
    """Structured registry record for the audit backends subsystem."""

    key: str = "audit.backends.registry"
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


def build_audit_backends_registry(**overrides: object) -> AuditBackendsRegistry:
    """Build a AuditBackendsRegistry instance with optional metadata overrides."""
    return AuditBackendsRegistry(metadata=dict(overrides))
