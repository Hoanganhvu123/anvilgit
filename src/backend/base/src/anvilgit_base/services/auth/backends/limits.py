"""auth.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthBackendsLimits:
    """Structured limits record for the auth backends subsystem."""

    key: str = "auth.backends.limits"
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


def build_auth_backends_limits(**overrides: object) -> AuthBackendsLimits:
    """Build a AuthBackendsLimits instance with optional metadata overrides."""
    return AuthBackendsLimits(metadata=dict(overrides))
