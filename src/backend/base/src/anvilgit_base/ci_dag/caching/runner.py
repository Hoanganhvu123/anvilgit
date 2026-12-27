"""`ci_dag.caching.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiDagCachingRunner:
    """Handles `runner` responsibilities within `ci_dag.caching`."""

    identifier: str = "ci_dag.caching.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ci_dag_caching_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `ci_dag.caching`."""
    return CiDagCachingRunner().execute(item or {})
