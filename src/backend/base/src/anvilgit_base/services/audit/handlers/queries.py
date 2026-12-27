"""audit.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditHandlersQueries:
    """Structured queries record for the audit handlers subsystem."""

    key: str = "audit.handlers.queries"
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


def build_audit_handlers_queries(**overrides: object) -> AuditHandlersQueries:
    """Build a AuditHandlersQueries instance with optional metadata overrides."""
    return AuditHandlersQueries(metadata=dict(overrides))
