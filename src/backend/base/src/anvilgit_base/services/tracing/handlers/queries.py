"""tracing.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingHandlersQueries:
    """Structured queries record for the tracing handlers subsystem."""

    key: str = "tracing.handlers.queries"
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


def build_tracing_handlers_queries(**overrides: object) -> TracingHandlersQueries:
    """Build a TracingHandlersQueries instance with optional metadata overrides."""
    return TracingHandlersQueries(metadata=dict(overrides))
