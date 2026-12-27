"""jobs.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class JobsSchemasModels:
    """Structured models record for the jobs schemas subsystem."""

    key: str = "jobs.schemas.models"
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


def build_jobs_schemas_models(**overrides: object) -> JobsSchemasModels:
    """Build a JobsSchemasModels instance with optional metadata overrides."""
    return JobsSchemasModels(metadata=dict(overrides))
