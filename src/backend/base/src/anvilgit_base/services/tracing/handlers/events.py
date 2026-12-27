"""tracing.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingHandlersEvents:
    """Structured events record for the tracing handlers subsystem."""

    key: str = "tracing.handlers.events"
    layer: str = "obs"
    active: bool = True
    tags: tuple[str, ...] = ("w3c_traceparent", "span_links", "batch_export")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_tracing_handlers_events(**overrides: object) -> TracingHandlersEvents:
    """Build a TracingHandlersEvents instance with optional metadata overrides."""
    return TracingHandlersEvents(metadata=dict(overrides))
