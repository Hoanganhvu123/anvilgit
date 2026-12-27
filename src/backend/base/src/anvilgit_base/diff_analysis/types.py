"""Data structures for AnvilGit `diff_analysis`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class DiffAnalysisContext:
    """Execution context carried through `diff_analysis` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class DiffAnalysisRecord:
    """Normalized record emitted by `diff_analysis`."""

    record_id: str
    domain: str = "diff_analysis"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
