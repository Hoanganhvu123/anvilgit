"""audit.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditSchemasModels:
    """Structured models record for the audit schemas subsystem."""

    key: str = "audit.schemas.models"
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


def build_audit_schemas_models(**overrides: object) -> AuditSchemasModels:
    """Build a AuditSchemasModels instance with optional metadata overrides."""
    return AuditSchemasModels(metadata=dict(overrides))
