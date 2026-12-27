"""auth.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthBackendsAdapter:
    """Structured adapter record for the auth backends subsystem."""

    key: str = "auth.backends.adapter"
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


def build_auth_backends_adapter(**overrides: object) -> AuthBackendsAdapter:
    """Build a AuthBackendsAdapter instance with optional metadata overrides."""
    return AuthBackendsAdapter(metadata=dict(overrides))
