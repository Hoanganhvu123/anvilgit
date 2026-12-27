"""audit.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditHandlersDispatch:
    """Structured dispatch record for the audit handlers subsystem."""

    key: str = "audit.handlers.dispatch"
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


def build_audit_handlers_dispatch(**overrides: object) -> AuditHandlersDispatch:
    """Build a AuditHandlersDispatch instance with optional metadata overrides."""
    return AuditHandlersDispatch(metadata=dict(overrides))
