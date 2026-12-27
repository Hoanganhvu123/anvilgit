"""search.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SearchHandlersEvents:
    """Structured events record for the search handlers subsystem."""

    key: str = "search.handlers.events"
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


def build_search_handlers_events(**overrides: object) -> SearchHandlersEvents:
    """Build a SearchHandlersEvents instance with optional metadata overrides."""
    return SearchHandlersEvents(metadata=dict(overrides))
