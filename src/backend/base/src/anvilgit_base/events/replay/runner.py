"""`events.replay.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsReplayRunner:
    """Handles `runner` responsibilities within `events.replay`."""

    identifier: str = "events.replay.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_events_replay_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `events.replay`."""
    return EventsReplayRunner().execute(item or {})
