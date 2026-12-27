"""`ai_evals.evidence.mapper` module for AnvilGit forge workflows."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AiEvalsEvidenceMapper:
    """Handles `mapper` responsibilities within `ai_evals.evidence`."""

    identifier: str = "ai_evals.evidence.mapper"
    enabled: bool = True
    version: str = "1.0.0"
    options: dict[str, object] = field(default_factory=dict)

    def execute(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "module": self.identifier,
            "enabled": self.enabled,
            "input_keys": sorted(item.keys()),
        }


def run_ai_evals_evidence_mapper(item: dict[str, object] | None = None) -> dict[str, object]:
    """Run default `mapper` logic for `ai_evals.evidence`."""
    return AiEvalsEvidenceMapper().execute(item or {})
