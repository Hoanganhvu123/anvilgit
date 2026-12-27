"""Data structures for AnvilGit `locales`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class LocalesContext:
    """Execution context carried through `locales` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class LocalesRecord:
    """Normalized record emitted by `locales`."""

    record_id: str
    domain: str = "locales"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
