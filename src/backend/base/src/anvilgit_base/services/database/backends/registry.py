"""database.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DatabaseBackendsRegistry:
    """Structured registry record for the database backends subsystem."""

    key: str = "database.backends.registry"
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


def build_database_backends_registry(**overrides: object) -> DatabaseBackendsRegistry:
    """Build a DatabaseBackendsRegistry instance with optional metadata overrides."""
    return DatabaseBackendsRegistry(metadata=dict(overrides))
