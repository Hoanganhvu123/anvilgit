"""`ci_dag.artifacts.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiDagArtifactsPlanner:
    """Handles `planner` responsibilities within `ci_dag.artifacts`."""

    identifier: str = "ci_dag.artifacts.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ci_dag_artifacts_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `ci_dag.artifacts`."""
    return CiDagArtifactsPlanner().execute(item or {})
