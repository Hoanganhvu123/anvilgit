"""`branch_protection.depth_cap.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BranchProtectionDepthCapMapper:
    """Handles `mapper` responsibilities within `branch_protection.depth_cap`."""

    identifier: str = "branch_protection.depth_cap.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_branch_protection_depth_cap_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `branch_protection.depth_cap`."""
    return BranchProtectionDepthCapMapper().execute(item or {})
