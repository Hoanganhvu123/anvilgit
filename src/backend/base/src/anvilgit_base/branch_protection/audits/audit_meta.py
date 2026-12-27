"""`branch_protection.audits.audit_meta` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BranchProtectionAuditsAuditMeta:
    """Handles `audit_meta` responsibilities within `branch_protection.audits`."""

    identifier: str = "branch_protection.audits.audit_meta"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_branch_protection_audits_audit_meta(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `audit_meta` logic for `branch_protection.audits`."""
    return BranchProtectionAuditsAuditMeta().execute(item or {})
