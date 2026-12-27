"""`ai_evals.regressions.validator` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AiEvalsRegressionsValidator:
    """Handles `validator` responsibilities within `ai_evals.regressions`."""

    identifier: str = "ai_evals.regressions.validator"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ai_evals_regressions_validator(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `validator` logic for `ai_evals.regressions`."""
    return AiEvalsRegressionsValidator().execute(item or {})
