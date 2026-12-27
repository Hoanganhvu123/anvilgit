"""Data models for Pytest Runner bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PytestRunnerEventEnvelope:
    """Normalized event envelope emitted by `pytest_runner`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class PytestRunnerSyncResult:
    """Summary returned after a Pytest Runner sync operation."""

    bundle: str = "pytest_runner"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
