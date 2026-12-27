"""authorization.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthorizationHandlersErrors:
    """Structured errors record for the authorization handlers subsystem."""

    key: str = "authorization.handlers.errors"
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


def build_authorization_handlers_errors(**overrides: object) -> AuthorizationHandlersErrors:
    """Build a AuthorizationHandlersErrors instance with optional metadata overrides."""
    return AuthorizationHandlersErrors(metadata=dict(overrides))
