"""Data structures for AnvilGit `serialization`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class SerializationContext:
    """Execution context carried through `serialization` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class SerializationRecord:
    """Normalized record emitted by `serialization`."""

    record_id: str
    domain: str = "serialization"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
