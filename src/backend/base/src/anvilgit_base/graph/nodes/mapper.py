"""`graph.nodes.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GraphNodesMapper:
    """Handles `mapper` responsibilities within `graph.nodes`."""

    identifier: str = "graph.nodes.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_graph_nodes_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `graph.nodes`."""
    return GraphNodesMapper().execute(item or {})
