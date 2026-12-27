"""`ci_dag.compiler.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiDagCompilerPlanner:
    """Handles `planner` responsibilities within `ci_dag.compiler`."""

    identifier: str = "ci_dag.compiler.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ci_dag_compiler_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `ci_dag.compiler`."""
    return CiDagCompilerPlanner().execute(item or {})
