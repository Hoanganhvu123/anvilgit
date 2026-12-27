"""`agent_trails.rubrics.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AgentTrailsRubricsSpec:
    """Handles `spec` responsibilities within `agent_trails.rubrics`."""

    identifier: str = "agent_trails.rubrics.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_agent_trails_rubrics_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `agent_trails.rubrics`."""
    return AgentTrailsRubricsSpec().execute(item or {})
