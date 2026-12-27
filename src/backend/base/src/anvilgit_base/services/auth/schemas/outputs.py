"""auth.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthSchemasOutputs:
    """Structured outputs record for the auth schemas subsystem."""

    key: str = "auth.schemas.outputs"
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


def build_auth_schemas_outputs(**overrides: object) -> AuthSchemasOutputs:
    """Build a AuthSchemasOutputs instance with optional metadata overrides."""
    return AuthSchemasOutputs(metadata=dict(overrides))
