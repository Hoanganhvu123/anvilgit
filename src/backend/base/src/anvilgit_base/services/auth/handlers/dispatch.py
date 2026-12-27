"""auth.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthHandlersDispatch:
    """Structured dispatch record for the auth handlers subsystem."""

    key: str = "auth.handlers.dispatch"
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


def build_auth_handlers_dispatch(**overrides: object) -> AuthHandlersDispatch:
    """Build a AuthHandlersDispatch instance with optional metadata overrides."""
    return AuthHandlersDispatch(metadata=dict(overrides))
