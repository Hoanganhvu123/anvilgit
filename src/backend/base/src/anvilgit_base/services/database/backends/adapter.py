"""database.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DatabaseBackendsAdapter:
    """Structured adapter record for the database backends subsystem."""

    key: str = "database.backends.adapter"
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


def build_database_backends_adapter(**overrides: object) -> DatabaseBackendsAdapter:
    """Build a DatabaseBackendsAdapter instance with optional metadata overrides."""
    return DatabaseBackendsAdapter(metadata=dict(overrides))
