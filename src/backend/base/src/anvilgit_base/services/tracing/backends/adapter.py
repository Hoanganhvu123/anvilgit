"""tracing.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingBackendsAdapter:
    """Structured adapter record for the tracing backends subsystem."""

    key: str = "tracing.backends.adapter"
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


def build_tracing_backends_adapter(**overrides: object) -> TracingBackendsAdapter:
    """Build a TracingBackendsAdapter instance with optional metadata overrides."""
    return TracingBackendsAdapter(metadata=dict(overrides))
