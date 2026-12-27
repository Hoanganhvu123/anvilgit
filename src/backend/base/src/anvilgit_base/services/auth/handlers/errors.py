"""auth.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthHandlersErrors:
    """Structured errors record for the auth handlers subsystem."""

    key: str = "auth.handlers.errors"
    layer: str = "identity"
    active: bool = True
    tags: tuple[str, ...] = ("jwt_hs256", "api_key_sha256", "jti_blacklist")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_auth_handlers_errors(**overrides: object) -> AuthHandlersErrors:
    """Build a AuthHandlersErrors instance with optional metadata overrides."""
    return AuthHandlersErrors(metadata=dict(overrides))
