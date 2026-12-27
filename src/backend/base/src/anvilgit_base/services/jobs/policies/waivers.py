"""jobs.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class JobsPoliciesWaivers:
    """Structured waivers record for the jobs policies subsystem."""

    key: str = "jobs.policies.waivers"
    layer: str = "async"
    active: bool = True
    tags: tuple[str, ...] = ("idempotent_key", "retry_backoff", "dead_letter")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_jobs_policies_waivers(**overrides: object) -> JobsPoliciesWaivers:
    """Build a JobsPoliciesWaivers instance with optional metadata overrides."""
    return JobsPoliciesWaivers(metadata=dict(overrides))
