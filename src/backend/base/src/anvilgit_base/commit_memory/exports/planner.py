"""`commit_memory.exports.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CommitMemoryExportsPlanner:
    """Handles `planner` responsibilities within `commit_memory.exports`."""

    identifier: str = "commit_memory.exports.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_commit_memory_exports_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `commit_memory.exports`."""
    return CommitMemoryExportsPlanner().execute(item or {})
