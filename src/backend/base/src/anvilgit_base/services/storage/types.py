"""Domain value types for the AnvilGit storage service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class StorageState(str, Enum):
    """Canonical lifecycle states for storage operations."""

    UPLOADING = "uploading"
    STORED = "stored"
    VERIFIED = "verified"
    EXPIRED = "expired"


SERVICE_CAPABILITIES: tuple[str, ...] = ("local_fs", "s3_compatible", "sha256_etag")
SERVICE_METRICS: tuple[str, ...] = ("bytes_written", "bytes_read", "checksum_err")


@dataclass(slots=True)
class StorageSnapshot:
    """Point-in-time operational snapshot for storage."""

    service: str = "storage"
    layer: str = "infra"
    state: StorageState = StorageState.UPLOADING
    active_items: int = 0
    counters: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "service": self.service,
            "layer": self.layer,
            "state": self.state.value,
            "active_items": self.active_items,
            "counters": dict(self.counters),
        }
