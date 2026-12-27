"""Data structures for AnvilGit `bisect_engine`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class BisectEngineContext:
    """Execution context carried through `bisect_engine` stages."""

    org_slug: str = "anvil-labs"
    repo_slug: str = "core-forge"
    actor: str = "agent-system"
    correlation_id: str = ""


@dataclass(slots=True)
class BisectEngineRecord:
    """Normalized record emitted by `bisect_engine`."""

    record_id: str
    domain: str = "bisect_engine"
    status: str = "ready"
    attributes: dict[str, object] = field(default_factory=dict)
