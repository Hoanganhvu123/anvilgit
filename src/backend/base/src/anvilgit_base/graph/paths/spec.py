"""`graph.paths.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class GraphPathsSpec:
    """Handles `spec` responsibilities within `graph.paths`."""

    identifier: str = "graph.paths.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_graph_paths_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `graph.paths`."""
    return GraphPathsSpec().execute(item or {})
