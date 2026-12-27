"""search.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SearchPoliciesQuotas:
    """Structured quotas record for the search policies subsystem."""

    key: str = "search.policies.quotas"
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


def build_search_policies_quotas(**overrides: object) -> SearchPoliciesQuotas:
    """Build a SearchPoliciesQuotas instance with optional metadata overrides."""
    return SearchPoliciesQuotas(metadata=dict(overrides))
