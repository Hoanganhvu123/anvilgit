"""`merge_engine.conflicts.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeEngineConflictsPlanner:
    """Handles `planner` responsibilities within `merge_engine.conflicts`."""

    identifier: str = "merge_engine.conflicts.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_merge_engine_conflicts_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `merge_engine.conflicts`."""
    return MergeEngineConflictsPlanner().execute(item or {})
