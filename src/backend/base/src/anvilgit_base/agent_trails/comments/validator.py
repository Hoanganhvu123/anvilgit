"""`agent_trails.comments.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AgentTrailsCommentsValidator:
    """Handles `validator` responsibilities within `agent_trails.comments`."""

    identifier: str = "agent_trails.comments.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_agent_trails_comments_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `agent_trails.comments`."""
    return AgentTrailsCommentsValidator().execute(item or {})
