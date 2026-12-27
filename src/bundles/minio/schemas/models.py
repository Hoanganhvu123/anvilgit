"""Data models for MinIO bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MinioEventEnvelope:
    """Normalized event envelope emitted by `minio`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class MinioSyncResult:
    """Summary returned after a MinIO sync operation."""

    bundle: str = "minio"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
