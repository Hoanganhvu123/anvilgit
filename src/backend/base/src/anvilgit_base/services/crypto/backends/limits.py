"""crypto.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CryptoBackendsLimits:
    """Structured limits record for the crypto backends subsystem."""

    key: str = "crypto.backends.limits"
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


def build_crypto_backends_limits(**overrides: object) -> CryptoBackendsLimits:
    """Build a CryptoBackendsLimits instance with optional metadata overrides."""
    return CryptoBackendsLimits(metadata=dict(overrides))
