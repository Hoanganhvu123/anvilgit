"""Data models for PyPI Registry bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PypiRegistryEventEnvelope:
    """Normalized event envelope emitted by `pypi_registry`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class PypiRegistrySyncResult:
    """Summary returned after a PyPI Registry sync operation."""

    bundle: str = "pypi_registry"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
