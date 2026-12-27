"""crypto.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CryptoHandlersDispatch:
    """Structured dispatch record for the crypto handlers subsystem."""

    key: str = "crypto.handlers.dispatch"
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


def build_crypto_handlers_dispatch(**overrides: object) -> CryptoHandlersDispatch:
    """Build a CryptoHandlersDispatch instance with optional metadata overrides."""
    return CryptoHandlersDispatch(metadata=dict(overrides))
