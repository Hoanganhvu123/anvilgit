"""authorization.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthorizationBackendsAdapter:
    """Structured adapter record for the authorization backends subsystem."""

    key: str = "authorization.backends.adapter"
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


def build_authorization_backends_adapter(**overrides: object) -> AuthorizationBackendsAdapter:
    """Build a AuthorizationBackendsAdapter instance with optional metadata overrides."""
    return AuthorizationBackendsAdapter(metadata=dict(overrides))
