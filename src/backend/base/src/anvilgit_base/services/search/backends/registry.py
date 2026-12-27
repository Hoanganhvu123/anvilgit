"""search.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SearchBackendsRegistry:
    """Structured registry record for the search backends subsystem."""

    key: str = "search.backends.registry"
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


def build_search_backends_registry(**overrides: object) -> SearchBackendsRegistry:
    """Build a SearchBackendsRegistry instance with optional metadata overrides."""
    return SearchBackendsRegistry(metadata=dict(overrides))
