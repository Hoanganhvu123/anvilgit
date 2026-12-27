"""database.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DatabaseHandlersErrors:
    """Structured errors record for the database handlers subsystem."""

    key: str = "database.handlers.errors"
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


def build_database_handlers_errors(**overrides: object) -> DatabaseHandlersErrors:
    """Build a DatabaseHandlersErrors instance with optional metadata overrides."""
    return DatabaseHandlersErrors(metadata=dict(overrides))
