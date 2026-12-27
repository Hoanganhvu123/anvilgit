"""Data structures for AnvilGit `field_typing`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class FieldTypingContext:
    """Execution context carried through `field_typing` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class FieldTypingRecord:
    """Normalized record emitted by `field_typing`."""

    record_id: str
    domain: str = "field_typing"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
