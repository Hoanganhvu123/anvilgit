"""jobs.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class JobsHandlersQueries:
    """Structured queries record for the jobs handlers subsystem."""

    key: str = "jobs.handlers.queries"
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


def build_jobs_handlers_queries(**overrides: object) -> JobsHandlersQueries:
    """Build a JobsHandlersQueries instance with optional metadata overrides."""
    return JobsHandlersQueries(metadata=dict(overrides))
