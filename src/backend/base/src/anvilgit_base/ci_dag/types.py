"""Data structures for AnvilGit `ci_dag`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class CiDagContext:
    """Execution context carried through `ci_dag` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class CiDagRecord:
    """Normalized record emitted by `ci_dag`."""

    record_id: str
    domain: str = "ci_dag"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
