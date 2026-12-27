"""socket.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketHandlersEvents:
    """Structured events record for the socket handlers subsystem."""

    key: str = "socket.handlers.events"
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


def build_socket_handlers_events(**overrides: object) -> SocketHandlersEvents:
    """Build a SocketHandlersEvents instance with optional metadata overrides."""
    return SocketHandlersEvents(metadata=dict(overrides))
