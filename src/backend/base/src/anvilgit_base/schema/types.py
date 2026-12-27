"""Data structures for AnvilGit `schema`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class SchemaContext:
    """Execution context carried through `schema` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class SchemaRecord:
    """Normalized record emitted by `schema`."""

    record_id: str
    domain: str = "schema"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
