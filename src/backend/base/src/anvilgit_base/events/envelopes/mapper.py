"""`events.envelopes.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsEnvelopesMapper:
    """Handles `mapper` responsibilities within `events.envelopes`."""

    identifier: str = "events.envelopes.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_events_envelopes_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `events.envelopes`."""
    return EventsEnvelopesMapper().execute(item or {})
