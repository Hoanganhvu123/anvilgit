"""`agent_trails.rubrics.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AgentTrailsRubricsMapper:
    """Handles `mapper` responsibilities within `agent_trails.rubrics`."""

    identifier: str = "agent_trails.rubrics.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_agent_trails_rubrics_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `agent_trails.rubrics`."""
    return AgentTrailsRubricsMapper().execute(item or {})
