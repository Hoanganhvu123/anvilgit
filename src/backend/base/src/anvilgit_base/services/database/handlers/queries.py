"""database.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DatabaseHandlersQueries:
    """Structured queries record for the database handlers subsystem."""

    key: str = "database.handlers.queries"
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


def build_database_handlers_queries(**overrides: object) -> DatabaseHandlersQueries:
    """Build a DatabaseHandlersQueries instance with optional metadata overrides."""
    return DatabaseHandlersQueries(metadata=dict(overrides))
