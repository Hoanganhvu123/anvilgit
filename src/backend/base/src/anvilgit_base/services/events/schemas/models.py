"""events.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EventsSchemasModels:
    """Structured models record for the events schemas subsystem."""

    key: str = "events.schemas.models"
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


def build_events_schemas_models(**overrides: object) -> EventsSchemasModels:
    """Build a EventsSchemasModels instance with optional metadata overrides."""
    return EventsSchemasModels(metadata=dict(overrides))
