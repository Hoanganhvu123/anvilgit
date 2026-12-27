"""socket.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketBackendsAdapter:
    """Structured adapter record for the socket backends subsystem."""

    key: str = "socket.backends.adapter"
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


def build_socket_backends_adapter(**overrides: object) -> SocketBackendsAdapter:
    """Build a SocketBackendsAdapter instance with optional metadata overrides."""
    return SocketBackendsAdapter(metadata=dict(overrides))
