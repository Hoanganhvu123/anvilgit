"""Data models for Bazel Remote bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BazelEventEnvelope:
    """Normalized event envelope emitted by `bazel`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class BazelSyncResult:
    """Summary returned after a Bazel Remote sync operation."""

    bundle: str = "bazel"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
