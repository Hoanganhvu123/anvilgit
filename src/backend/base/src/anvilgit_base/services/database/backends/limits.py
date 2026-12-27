"""database.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DatabaseBackendsLimits:
    """Structured limits record for the database backends subsystem."""

    key: str = "database.backends.limits"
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


def build_database_backends_limits(**overrides: object) -> DatabaseBackendsLimits:
    """Build a DatabaseBackendsLimits instance with optional metadata overrides."""
    return DatabaseBackendsLimits(metadata=dict(overrides))
