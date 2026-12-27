"""search.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SearchSchemasModels:
    """Structured models record for the search schemas subsystem."""

    key: str = "search.schemas.models"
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


def build_search_schemas_models(**overrides: object) -> SearchSchemasModels:
    """Build a SearchSchemasModels instance with optional metadata overrides."""
    return SearchSchemasModels(metadata=dict(overrides))
