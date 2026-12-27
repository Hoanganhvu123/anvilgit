"""authorization.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthorizationSchemasModels:
    """Structured models record for the authorization schemas subsystem."""

    key: str = "authorization.schemas.models"
    layer: str = "identity"
    active: bool = True
    tags: tuple[str, ...] = ("org_rbac", "repo_acl", "branch_scope")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_authorization_schemas_models(**overrides: object) -> AuthorizationSchemasModels:
    """Build a AuthorizationSchemasModels instance with optional metadata overrides."""
    return AuthorizationSchemasModels(metadata=dict(overrides))
