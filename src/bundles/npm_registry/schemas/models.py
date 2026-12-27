"""Data models for npm Registry bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class NpmRegistryEventEnvelope:
    """Normalized event envelope emitted by `npm_registry`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class NpmRegistrySyncResult:
    """Summary returned after a npm Registry sync operation."""

    bundle: str = "npm_registry"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
