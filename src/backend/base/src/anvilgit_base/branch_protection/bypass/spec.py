"""`branch_protection.bypass.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BranchProtectionBypassSpec:
    """Handles `spec` responsibilities within `branch_protection.bypass`."""

    identifier: str = "branch_protection.bypass.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_branch_protection_bypass_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `branch_protection.bypass`."""
    return BranchProtectionBypassSpec().execute(item or {})
