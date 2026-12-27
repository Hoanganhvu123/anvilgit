"""search.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SearchHandlersDispatch:
    """Structured dispatch record for the search handlers subsystem."""

    key: str = "search.handlers.dispatch"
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


def build_search_handlers_dispatch(**overrides: object) -> SearchHandlersDispatch:
    """Build a SearchHandlersDispatch instance with optional metadata overrides."""
    return SearchHandlersDispatch(metadata=dict(overrides))
