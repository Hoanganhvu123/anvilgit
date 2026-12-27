"""tracing.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingPoliciesGuards:
    """Structured guards record for the tracing policies subsystem."""

    key: str = "tracing.policies.guards"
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


def build_tracing_policies_guards(**overrides: object) -> TracingPoliciesGuards:
    """Build a TracingPoliciesGuards instance with optional metadata overrides."""
    return TracingPoliciesGuards(metadata=dict(overrides))
