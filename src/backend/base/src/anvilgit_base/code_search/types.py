"""Data structures for AnvilGit `code_search`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class CodeSearchContext:
    """Execution context carried through `code_search` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class CodeSearchRecord:
    """Normalized record emitted by `code_search`."""

    record_id: str
    domain: str = "code_search"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
