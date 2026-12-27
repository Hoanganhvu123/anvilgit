"""auth.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthPoliciesWaivers:
    """Structured waivers record for the auth policies subsystem."""

    key: str = "auth.policies.waivers"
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


def build_auth_policies_waivers(**overrides: object) -> AuthPoliciesWaivers:
    """Build a AuthPoliciesWaivers instance with optional metadata overrides."""
    return AuthPoliciesWaivers(metadata=dict(overrides))
