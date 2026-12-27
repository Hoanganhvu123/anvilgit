"""crypto.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CryptoPoliciesGuards:
    """Structured guards record for the crypto policies subsystem."""

    key: str = "crypto.policies.guards"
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


def build_crypto_policies_guards(**overrides: object) -> CryptoPoliciesGuards:
    """Build a CryptoPoliciesGuards instance with optional metadata overrides."""
    return CryptoPoliciesGuards(metadata=dict(overrides))
