"""`merge_engine.priority.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeEnginePriorityPlanner:
    """Handles `planner` responsibilities within `merge_engine.priority`."""

    identifier: str = "merge_engine.priority.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_merge_engine_priority_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `merge_engine.priority`."""
    return MergeEnginePriorityPlanner().execute(item or {})
