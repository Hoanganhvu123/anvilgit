"""`anvilgit_stepflow.evaluators.trail_rubric` module."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class EvaluatorsTrailRubric:
    """StepFlow `trail_rubric` component under `evaluators`."""

    name: str = "evaluators.trail_rubric"
    enabled: bool = True
    config: dict[str, object] = field(default_factory=dict)

    def run(self, context: dict[str, object] | None = None) -> dict[str, object]:
        ctx = dict(context or {})
        return {
            "component": self.name,
            "enabled": self.enabled,
            "status": "ok",
            "context_keys": sorted(ctx.keys()),
        }
