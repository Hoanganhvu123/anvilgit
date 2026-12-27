"""`graph.cycles.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GraphCyclesPlanner:
    """Handles `planner` responsibilities within `graph.cycles`."""

    identifier: str = "graph.cycles.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_graph_cycles_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `graph.cycles`."""
    return GraphCyclesPlanner().execute(item or {})
