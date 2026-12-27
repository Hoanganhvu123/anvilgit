"""socket.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketSchemasModels:
    """Structured models record for the socket schemas subsystem."""

    key: str = "socket.schemas.models"
    layer: str = "realtime"
    active: bool = True
    tags: tuple[str, ...] = ("sse_stream", "topic_auth", "heartbeat")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_socket_schemas_models(**overrides: object) -> SocketSchemasModels:
    """Build a SocketSchemasModels instance with optional metadata overrides."""
    return SocketSchemasModels(metadata=dict(overrides))
