"""socket.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketSchemasInputs:
    """Structured inputs record for the socket schemas subsystem."""

    key: str = "socket.schemas.inputs"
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


def build_socket_schemas_inputs(**overrides: object) -> SocketSchemasInputs:
    """Build a SocketSchemasInputs instance with optional metadata overrides."""
    return SocketSchemasInputs(metadata=dict(overrides))
