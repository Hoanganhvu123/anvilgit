"""Data models for Cargo Registry bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CargoRegistryEventEnvelope:
    """Normalized event envelope emitted by `cargo_registry`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class CargoRegistrySyncResult:
    """Summary returned after a Cargo Registry sync operation."""

    bundle: str = "cargo_registry"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
