"""authorization.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthorizationHandlersEvents:
    """Structured events record for the authorization handlers subsystem."""

    key: str = "authorization.handlers.events"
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


def build_authorization_handlers_events(**overrides: object) -> AuthorizationHandlersEvents:
    """Build a AuthorizationHandlersEvents instance with optional metadata overrides."""
    return AuthorizationHandlersEvents(metadata=dict(overrides))
