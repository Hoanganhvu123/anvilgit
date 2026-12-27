"""socket.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketBackendsRegistry:
    """Structured registry record for the socket backends subsystem."""

    key: str = "socket.backends.registry"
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


def build_socket_backends_registry(**overrides: object) -> SocketBackendsRegistry:
    """Build a SocketBackendsRegistry instance with optional metadata overrides."""
    return SocketBackendsRegistry(metadata=dict(overrides))
