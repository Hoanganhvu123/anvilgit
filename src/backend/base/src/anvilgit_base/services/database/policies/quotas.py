"""database.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DatabasePoliciesQuotas:
    """Structured quotas record for the database policies subsystem."""

    key: str = "database.policies.quotas"
    layer: str = "infra"
    active: bool = True
    tags: tuple[str, ...] = ("sqlite_wal", "postgres_async", "savepoint")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_database_policies_quotas(**overrides: object) -> DatabasePoliciesQuotas:
    """Build a DatabasePoliciesQuotas instance with optional metadata overrides."""
    return DatabasePoliciesQuotas(metadata=dict(overrides))
