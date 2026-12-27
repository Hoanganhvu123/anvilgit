"""`ci_dag.stages.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiDagStagesPlanner:
    """Handles `planner` responsibilities within `ci_dag.stages`."""

    identifier: str = "ci_dag.stages.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ci_dag_stages_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `ci_dag.stages`."""
    return CiDagStagesPlanner().execute(item or {})
