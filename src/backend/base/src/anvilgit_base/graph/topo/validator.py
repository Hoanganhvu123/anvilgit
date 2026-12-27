"""`graph.topo.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GraphTopoValidator:
    """Handles `validator` responsibilities within `graph.topo`."""

    identifier: str = "graph.topo.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_graph_topo_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `graph.topo`."""
    return GraphTopoValidator().execute(item or {})
