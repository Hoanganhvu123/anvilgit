"""socket.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketHandlersErrors:
    """Structured errors record for the socket handlers subsystem."""

    key: str = "socket.handlers.errors"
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


def build_socket_handlers_errors(**overrides: object) -> SocketHandlersErrors:
    """Build a SocketHandlersErrors instance with optional metadata overrides."""
    return SocketHandlersErrors(metadata=dict(overrides))
