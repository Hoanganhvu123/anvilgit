"""`ci_dag.matrix.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiDagMatrixRunner:
    """Handles `runner` responsibilities within `ci_dag.matrix`."""

    identifier: str = "ci_dag.matrix.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ci_dag_matrix_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `ci_dag.matrix`."""
    return CiDagMatrixRunner().execute(item or {})
