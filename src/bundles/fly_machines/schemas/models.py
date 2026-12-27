"""Data models for Fly Machines bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class FlyMachinesEventEnvelope:
    """Normalized event envelope emitted by `fly_machines`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class FlyMachinesSyncResult:
    """Summary returned after a Fly Machines sync operation."""

    bundle: str = "fly_machines"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
