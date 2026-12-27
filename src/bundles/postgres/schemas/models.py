"""Data models for PostgreSQL bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PostgresEventEnvelope:
    """Normalized event envelope emitted by `postgres`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class PostgresSyncResult:
    """Summary returned after a PostgreSQL sync operation."""

    bundle: str = "postgres"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
