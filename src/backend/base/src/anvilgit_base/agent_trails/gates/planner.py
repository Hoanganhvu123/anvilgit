"""`agent_trails.gates.planner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AgentTrailsGatesPlanner:
    """Handles `planner` responsibilities within `agent_trails.gates`."""

    identifier: str = "agent_trails.gates.planner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_agent_trails_gates_planner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `planner` logic for `agent_trails.gates`."""
    return AgentTrailsGatesPlanner().execute(item or {})
