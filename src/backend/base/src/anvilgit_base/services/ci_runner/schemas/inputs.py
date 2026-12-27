"""ci_runner.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CiRunnerSchemasInputs:
    """Structured inputs record for the ci_runner schemas subsystem."""

    key: str = "ci_runner.schemas.inputs"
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


def build_ci_runner_schemas_inputs(**overrides: object) -> CiRunnerSchemasInputs:
    """Build a CiRunnerSchemasInputs instance with optional metadata overrides."""
    return CiRunnerSchemasInputs(metadata=dict(overrides))
