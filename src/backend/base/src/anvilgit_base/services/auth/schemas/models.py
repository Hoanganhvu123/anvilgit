"""auth.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthSchemasModels:
    """Structured models record for the auth schemas subsystem."""

    key: str = "auth.schemas.models"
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


def build_auth_schemas_models(**overrides: object) -> AuthSchemasModels:
    """Build a AuthSchemasModels instance with optional metadata overrides."""
    return AuthSchemasModels(metadata=dict(overrides))
