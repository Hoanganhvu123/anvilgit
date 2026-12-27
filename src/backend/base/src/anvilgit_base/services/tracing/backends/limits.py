"""tracing.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingBackendsLimits:
    """Structured limits record for the tracing backends subsystem."""

    key: str = "tracing.backends.limits"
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


def build_tracing_backends_limits(**overrides: object) -> TracingBackendsLimits:
    """Build a TracingBackendsLimits instance with optional metadata overrides."""
    return TracingBackendsLimits(metadata=dict(overrides))
