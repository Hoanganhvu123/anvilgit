"""jobs.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class JobsHandlersDispatch:
    """Structured dispatch record for the jobs handlers subsystem."""

    key: str = "jobs.handlers.dispatch"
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


def build_jobs_handlers_dispatch(**overrides: object) -> JobsHandlersDispatch:
    """Build a JobsHandlersDispatch instance with optional metadata overrides."""
    return JobsHandlersDispatch(metadata=dict(overrides))
