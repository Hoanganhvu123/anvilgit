"""auth.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthPoliciesQuotas:
    """Structured quotas record for the auth policies subsystem."""

    key: str = "auth.policies.quotas"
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


def build_auth_policies_quotas(**overrides: object) -> AuthPoliciesQuotas:
    """Build a AuthPoliciesQuotas instance with optional metadata overrides."""
    return AuthPoliciesQuotas(metadata=dict(overrides))
