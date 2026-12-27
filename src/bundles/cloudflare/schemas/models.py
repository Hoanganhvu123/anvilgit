"""Data models for Cloudflare bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CloudflareEventEnvelope:
    """Normalized event envelope emitted by `cloudflare`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class CloudflareSyncResult:
    """Summary returned after a Cloudflare sync operation."""

    bundle: str = "cloudflare"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
