"""auth.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthBackendsRegistry:
    """Structured registry record for the auth backends subsystem."""

    key: str = "auth.backends.registry"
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


def build_auth_backends_registry(**overrides: object) -> AuthBackendsRegistry:
    """Build a AuthBackendsRegistry instance with optional metadata overrides."""
    return AuthBackendsRegistry(metadata=dict(overrides))
