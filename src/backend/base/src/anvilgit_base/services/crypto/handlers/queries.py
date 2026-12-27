"""crypto.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CryptoHandlersQueries:
    """Structured queries record for the crypto handlers subsystem."""

    key: str = "crypto.handlers.queries"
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


def build_crypto_handlers_queries(**overrides: object) -> CryptoHandlersQueries:
    """Build a CryptoHandlersQueries instance with optional metadata overrides."""
    return CryptoHandlersQueries(metadata=dict(overrides))
