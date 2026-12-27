"""jobs.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class JobsBackendsLimits:
    """Structured limits record for the jobs backends subsystem."""

    key: str = "jobs.backends.limits"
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


def build_jobs_backends_limits(**overrides: object) -> JobsBackendsLimits:
    """Build a JobsBackendsLimits instance with optional metadata overrides."""
    return JobsBackendsLimits(metadata=dict(overrides))
