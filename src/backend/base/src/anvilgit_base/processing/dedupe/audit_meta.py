"""`processing.dedupe.audit_meta` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ProcessingDedupeAuditMeta:
    """Handles `audit_meta` responsibilities within `processing.dedupe`."""

    identifier: str = "processing.dedupe.audit_meta"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_processing_dedupe_audit_meta(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `audit_meta` logic for `processing.dedupe`."""
    return ProcessingDedupeAuditMeta().execute(item or {})
