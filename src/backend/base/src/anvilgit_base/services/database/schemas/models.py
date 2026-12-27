"""database.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DatabaseSchemasModels:
    """Structured models record for the database schemas subsystem."""

    key: str = "database.schemas.models"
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


def build_database_schemas_models(**overrides: object) -> DatabaseSchemasModels:
    """Build a DatabaseSchemasModels instance with optional metadata overrides."""
    return DatabaseSchemasModels(metadata=dict(overrides))
