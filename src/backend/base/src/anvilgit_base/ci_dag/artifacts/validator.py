"""`ci_dag.artifacts.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiDagArtifactsValidator:
    """Handles `validator` responsibilities within `ci_dag.artifacts`."""

    identifier: str = "ci_dag.artifacts.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ci_dag_artifacts_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `ci_dag.artifacts`."""
    return CiDagArtifactsValidator().execute(item or {})
