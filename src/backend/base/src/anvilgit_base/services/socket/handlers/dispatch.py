"""socket.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketHandlersDispatch:
    """Structured dispatch record for the socket handlers subsystem."""

    key: str = "socket.handlers.dispatch"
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


def build_socket_handlers_dispatch(**overrides: object) -> SocketHandlersDispatch:
    """Build a SocketHandlersDispatch instance with optional metadata overrides."""
    return SocketHandlersDispatch(metadata=dict(overrides))
