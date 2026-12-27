"""`branch_protection.locks.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BranchProtectionLocksMapper:
    """Handles `mapper` responsibilities within `branch_protection.locks`."""

    identifier: str = "branch_protection.locks.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_branch_protection_locks_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `branch_protection.locks`."""
    return BranchProtectionLocksMapper().execute(item or {})
