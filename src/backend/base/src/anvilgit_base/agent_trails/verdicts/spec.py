"""`agent_trails.verdicts.spec` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AgentTrailsVerdictsSpec:
    """Handles `spec` responsibilities within `agent_trails.verdicts`."""

    identifier: str = "agent_trails.verdicts.spec"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_agent_trails_verdicts_spec(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `spec` logic for `agent_trails.verdicts`."""
    return AgentTrailsVerdictsSpec().execute(item or {})
