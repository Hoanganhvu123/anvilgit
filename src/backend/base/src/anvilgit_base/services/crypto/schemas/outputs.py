"""crypto.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CryptoSchemasOutputs:
    """Structured outputs record for the crypto schemas subsystem."""

    key: str = "crypto.schemas.outputs"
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


def build_crypto_schemas_outputs(**overrides: object) -> CryptoSchemasOutputs:
    """Build a CryptoSchemasOutputs instance with optional metadata overrides."""
    return CryptoSchemasOutputs(metadata=dict(overrides))
