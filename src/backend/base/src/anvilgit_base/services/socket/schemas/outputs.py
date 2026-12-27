"""socket.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketSchemasOutputs:
    """Structured outputs record for the socket schemas subsystem."""

    key: str = "socket.schemas.outputs"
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


def build_socket_schemas_outputs(**overrides: object) -> SocketSchemasOutputs:
    """Build a SocketSchemasOutputs instance with optional metadata overrides."""
    return SocketSchemasOutputs(metadata=dict(overrides))
