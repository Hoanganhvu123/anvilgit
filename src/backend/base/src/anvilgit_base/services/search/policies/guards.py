"""search.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SearchPoliciesGuards:
    """Structured guards record for the search policies subsystem."""

    key: str = "search.policies.guards"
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


def build_search_policies_guards(**overrides: object) -> SearchPoliciesGuards:
    """Build a SearchPoliciesGuards instance with optional metadata overrides."""
    return SearchPoliciesGuards(metadata=dict(overrides))
