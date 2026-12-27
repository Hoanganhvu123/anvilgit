"""crypto.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CryptoPoliciesQuotas:
    """Structured quotas record for the crypto policies subsystem."""

    key: str = "crypto.policies.quotas"
    layer: str = "security"
    active: bool = True
    tags: tuple[str, ...] = ("hmac_sha256", "sha256_digest", "key_rotation")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_crypto_policies_quotas(**overrides: object) -> CryptoPoliciesQuotas:
    """Build a CryptoPoliciesQuotas instance with optional metadata overrides."""
    return CryptoPoliciesQuotas(metadata=dict(overrides))
