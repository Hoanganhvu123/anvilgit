"""events.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsSchemasInputs:
    """Structured inputs record for the events schemas subsystem."""

    key: str = "events.schemas.inputs"
    layer: str = "async"
    active: bool = True
    tags: tuple[str, ...] = ("topic_glob", "ordered_key", "replay_log")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_events_schemas_inputs(**overrides: object) -> EventsSchemasInputs:
    """Build a EventsSchemasInputs instance with optional metadata overrides."""
    return EventsSchemasInputs(metadata=dict(overrides))
