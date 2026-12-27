"""Data models for E2B Sandbox bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class E2bSandboxEventEnvelope:
    """Normalized event envelope emitted by `e2b_sandbox`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class E2bSandboxSyncResult:
    """Summary returned after a E2B Sandbox sync operation."""

    bundle: str = "e2b_sandbox"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
