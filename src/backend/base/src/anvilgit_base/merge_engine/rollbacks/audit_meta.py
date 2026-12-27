"""`merge_engine.rollbacks.audit_meta` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeEngineRollbacksAuditMeta:
    """Handles `audit_meta` responsibilities within `merge_engine.rollbacks`."""

    identifier: str = "merge_engine.rollbacks.audit_meta"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_merge_engine_rollbacks_audit_meta(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `audit_meta` logic for `merge_engine.rollbacks`."""
    return MergeEngineRollbacksAuditMeta().execute(item or {})
