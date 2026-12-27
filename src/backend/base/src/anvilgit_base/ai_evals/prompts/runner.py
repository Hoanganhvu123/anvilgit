"""`ai_evals.prompts.runner` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AiEvalsPromptsRunner:
    """Handles `runner` responsibilities within `ai_evals.prompts`."""

    identifier: str = "ai_evals.prompts.runner"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ai_evals_prompts_runner(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `runner` logic for `ai_evals.prompts`."""
    return AiEvalsPromptsRunner().execute(item or {})
