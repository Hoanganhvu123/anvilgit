"""`events.envelopes.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsEnvelopesRunner:
    """Handles `runner` responsibilities within `events.envelopes`."""

    identifier: str = "events.envelopes.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_events_envelopes_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `events.envelopes`."""
    return EventsEnvelopesRunner().execute(item or {})
