"""authorization.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthorizationHandlersQueries:
    """Structured queries record for the authorization handlers subsystem."""

    key: str = "authorization.handlers.queries"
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


def build_authorization_handlers_queries(**overrides: object) -> AuthorizationHandlersQueries:
    """Build a AuthorizationHandlersQueries instance with optional metadata overrides."""
    return AuthorizationHandlersQueries(metadata=dict(overrides))
