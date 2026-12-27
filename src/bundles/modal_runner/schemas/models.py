"""Data models for Modal Runner bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ModalRunnerEventEnvelope:
    """Normalized event envelope emitted by `modal_runner`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class ModalRunnerSyncResult:
    """Summary returned after a Modal Runner sync operation."""

    bundle: str = "modal_runner"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
