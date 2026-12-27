"""crypto.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CryptoPoliciesWaivers:
    """Structured waivers record for the crypto policies subsystem."""

    key: str = "crypto.policies.waivers"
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


def build_crypto_policies_waivers(**overrides: object) -> CryptoPoliciesWaivers:
    """Build a CryptoPoliciesWaivers instance with optional metadata overrides."""
    return CryptoPoliciesWaivers(metadata=dict(overrides))
