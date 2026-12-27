"""tracing.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TracingSchemasModels:
    """Structured models record for the tracing schemas subsystem."""

    key: str = "tracing.schemas.models"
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


def build_tracing_schemas_models(**overrides: object) -> TracingSchemasModels:
    """Build a TracingSchemasModels instance with optional metadata overrides."""
    return TracingSchemasModels(metadata=dict(overrides))
