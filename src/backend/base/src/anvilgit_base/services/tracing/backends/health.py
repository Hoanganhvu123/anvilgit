"""tracing.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingBackendsHealth:
    """Structured health record for the tracing backends subsystem."""

    key: str = "tracing.backends.health"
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


def build_tracing_backends_health(**overrides: object) -> TracingBackendsHealth:
    """Build a TracingBackendsHealth instance with optional metadata overrides."""
    return TracingBackendsHealth(metadata=dict(overrides))
