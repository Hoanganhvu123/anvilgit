"""`graph.cycles.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GraphCyclesSpec:
    """Handles `spec` responsibilities within `graph.cycles`."""

    identifier: str = "graph.cycles.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_graph_cycles_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `graph.cycles`."""
    return GraphCyclesSpec().execute(item or {})
