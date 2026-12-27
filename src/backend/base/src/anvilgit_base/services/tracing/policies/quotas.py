"""tracing.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingPoliciesQuotas:
    """Structured quotas record for the tracing policies subsystem."""

    key: str = "tracing.policies.quotas"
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


def build_tracing_policies_quotas(**overrides: object) -> TracingPoliciesQuotas:
    """Build a TracingPoliciesQuotas instance with optional metadata overrides."""
    return TracingPoliciesQuotas(metadata=dict(overrides))
