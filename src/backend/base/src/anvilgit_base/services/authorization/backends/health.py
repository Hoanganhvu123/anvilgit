"""authorization.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthorizationBackendsHealth:
    """Structured health record for the authorization backends subsystem."""

    key: str = "authorization.backends.health"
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


def build_authorization_backends_health(**overrides: object) -> AuthorizationBackendsHealth:
    """Build a AuthorizationBackendsHealth instance with optional metadata overrides."""
    return AuthorizationBackendsHealth(metadata=dict(overrides))
