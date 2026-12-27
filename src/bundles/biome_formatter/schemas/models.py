"""Data models for Biome Formatter bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BiomeFormatterEventEnvelope:
    """Normalized event envelope emitted by `biome_formatter`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class BiomeFormatterSyncResult:
    """Summary returned after a Biome Formatter sync operation."""

    bundle: str = "biome_formatter"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
