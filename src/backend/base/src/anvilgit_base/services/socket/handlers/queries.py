"""socket.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketHandlersQueries:
    """Structured queries record for the socket handlers subsystem."""

    key: str = "socket.handlers.queries"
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


def build_socket_handlers_queries(**overrides: object) -> SocketHandlersQueries:
    """Build a SocketHandlersQueries instance with optional metadata overrides."""
    return SocketHandlersQueries(metadata=dict(overrides))
