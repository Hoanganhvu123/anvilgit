"""tracing.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingPoliciesWaivers:
    """Structured waivers record for the tracing policies subsystem."""

    key: str = "tracing.policies.waivers"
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


def build_tracing_policies_waivers(**overrides: object) -> TracingPoliciesWaivers:
    """Build a TracingPoliciesWaivers instance with optional metadata overrides."""
    return TracingPoliciesWaivers(metadata=dict(overrides))
