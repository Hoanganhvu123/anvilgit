"""search.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SearchSchemasOutputs:
    """Structured outputs record for the search schemas subsystem."""

    key: str = "search.schemas.outputs"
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


def build_search_schemas_outputs(**overrides: object) -> SearchSchemasOutputs:
    """Build a SearchSchemasOutputs instance with optional metadata overrides."""
    return SearchSchemasOutputs(metadata=dict(overrides))
