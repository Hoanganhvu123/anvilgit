"""Data models for Buildkite bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BuildkiteEventEnvelope:
    """Normalized event envelope emitted by `buildkite`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class BuildkiteSyncResult:
    """Summary returned after a Buildkite sync operation."""

    bundle: str = "buildkite"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
