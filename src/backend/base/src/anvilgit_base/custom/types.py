"""Data structures for AnvilGit `custom`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class CustomContext:
    """Execution context carried through `custom` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class CustomRecord:
    """Normalized record emitted by `custom`."""

    record_id: str
    domain: str = "custom"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
