"""`ci_dag.stages.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiDagStagesSpec:
    """Handles `spec` responsibilities within `ci_dag.stages`."""

    identifier: str = "ci_dag.stages.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ci_dag_stages_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `ci_dag.stages`."""
    return CiDagStagesSpec().execute(item or {})
