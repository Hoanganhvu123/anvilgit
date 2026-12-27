"""events.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsSchemasOutputs:
    """Structured outputs record for the events schemas subsystem."""

    key: str = "events.schemas.outputs"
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


def build_events_schemas_outputs(**overrides: object) -> EventsSchemasOutputs:
    """Build a EventsSchemasOutputs instance with optional metadata overrides."""
    return EventsSchemasOutputs(metadata=dict(overrides))
