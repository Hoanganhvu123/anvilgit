"""Data models for Redis bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class RedisEventEnvelope:
    """Normalized event envelope emitted by `redis`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class RedisSyncResult:
    """Summary returned after a Redis sync operation."""

    bundle: str = "redis"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
