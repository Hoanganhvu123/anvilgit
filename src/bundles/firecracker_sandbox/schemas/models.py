"""Data models for Firecracker MicroVM bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class FirecrackerSandboxEventEnvelope:
    """Normalized event envelope emitted by `firecracker_sandbox`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class FirecrackerSandboxSyncResult:
    """Summary returned after a Firecracker MicroVM sync operation."""

    bundle: str = "firecracker_sandbox"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
