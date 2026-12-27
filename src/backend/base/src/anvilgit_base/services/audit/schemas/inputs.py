"""audit.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuditSchemasInputs:
    """Structured inputs record for the audit schemas subsystem."""

    key: str = "audit.schemas.inputs"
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


def build_audit_schemas_inputs(**overrides: object) -> AuditSchemasInputs:
    """Build a AuditSchemasInputs instance with optional metadata overrides."""
    return AuditSchemasInputs(metadata=dict(overrides))
