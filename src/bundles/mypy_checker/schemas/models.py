"""Data models for mypy Checker bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MypyCheckerEventEnvelope:
    """Normalized event envelope emitted by `mypy_checker`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class MypyCheckerSyncResult:
    """Summary returned after a mypy Checker sync operation."""

    bundle: str = "mypy_checker"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
