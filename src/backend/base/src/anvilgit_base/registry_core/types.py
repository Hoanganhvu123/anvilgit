"""Data structures for AnvilGit `registry_core`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class RegistryCoreContext:
    """Execution context carried through `registry_core` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class RegistryCoreRecord:
    """Normalized record emitted by `registry_core`."""

    record_id: str
    domain: str = "registry_core"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
