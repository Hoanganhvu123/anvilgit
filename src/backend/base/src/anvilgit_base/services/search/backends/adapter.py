"""search.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SearchBackendsAdapter:
    """Structured adapter record for the search backends subsystem."""

    key: str = "search.backends.adapter"
    layer: str = "discovery"
    active: bool = True
    tags: tuple[str, ...] = ("trigram_idx", "symbol_lookup", "change_id_find")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_search_backends_adapter(**overrides: object) -> SearchBackendsAdapter:
    """Build a SearchBackendsAdapter instance with optional metadata overrides."""
    return SearchBackendsAdapter(metadata=dict(overrides))
