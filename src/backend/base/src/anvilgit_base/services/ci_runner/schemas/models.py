"""ci_runner.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiRunnerSchemasModels:
    """Structured models record for the ci_runner schemas subsystem."""

    key: str = "ci_runner.schemas.models"
    layer: str = "ci"
    active: bool = True
    tags: tuple[str, ...] = ("stack_fast", "queue_full", "lease_renew")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_ci_runner_schemas_models(**overrides: object) -> CiRunnerSchemasModels:
    """Build a CiRunnerSchemasModels instance with optional metadata overrides."""
    return CiRunnerSchemasModels(metadata=dict(overrides))
