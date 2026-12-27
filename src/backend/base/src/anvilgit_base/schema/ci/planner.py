"""`schema.ci.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SchemaCiPlanner:
    """Handles `planner` responsibilities within `schema.ci`."""

    identifier: str = "schema.ci.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_schema_ci_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `schema.ci`."""
    return SchemaCiPlanner().execute(item or {})
