"""`branch_protection.patterns.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BranchProtectionPatternsPlanner:
    """Handles `planner` responsibilities within `branch_protection.patterns`."""

    identifier: str = "branch_protection.patterns.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_branch_protection_patterns_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `branch_protection.patterns`."""
    return BranchProtectionPatternsPlanner().execute(item or {})
