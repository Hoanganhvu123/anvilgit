"""`agent_trails.waivers.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AgentTrailsWaiversValidator:
    """Handles `validator` responsibilities within `agent_trails.waivers`."""

    identifier: str = "agent_trails.waivers.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_agent_trails_waivers_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `agent_trails.waivers`."""
    return AgentTrailsWaiversValidator().execute(item or {})
