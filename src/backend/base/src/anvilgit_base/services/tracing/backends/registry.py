"""tracing.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingBackendsRegistry:
    """Structured registry record for the tracing backends subsystem."""

    key: str = "tracing.backends.registry"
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


def build_tracing_backends_registry(**overrides: object) -> TracingBackendsRegistry:
    """Build a TracingBackendsRegistry instance with optional metadata overrides."""
    return TracingBackendsRegistry(metadata=dict(overrides))
