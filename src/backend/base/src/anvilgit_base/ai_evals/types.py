"""Data structures for AnvilGit `ai_evals`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class AiEvalsContext:
    """Execution context carried through `ai_evals` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class AiEvalsRecord:
    """Normalized record emitted by `ai_evals`."""

    record_id: str
    domain: str = "ai_evals"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
