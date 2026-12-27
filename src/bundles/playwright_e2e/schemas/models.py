"""Data models for Playwright E2E bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PlaywrightE2eEventEnvelope:
    """Normalized event envelope emitted by `playwright_e2e`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class PlaywrightE2eSyncResult:
    """Summary returned after a Playwright E2E sync operation."""

    bundle: str = "playwright_e2e"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
