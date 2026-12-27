"""`branch_protection.signatures.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BranchProtectionSignaturesPlanner:
    """Handles `planner` responsibilities within `branch_protection.signatures`."""

    identifier: str = "branch_protection.signatures.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_branch_protection_signatures_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `branch_protection.signatures`."""
    return BranchProtectionSignaturesPlanner().execute(item or {})
