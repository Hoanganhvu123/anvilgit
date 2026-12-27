"""search.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SearchHandlersQueries:
    """Structured queries record for the search handlers subsystem."""

    key: str = "search.handlers.queries"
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


def build_search_handlers_queries(**overrides: object) -> SearchHandlersQueries:
    """Build a SearchHandlersQueries instance with optional metadata overrides."""
    return SearchHandlersQueries(metadata=dict(overrides))
