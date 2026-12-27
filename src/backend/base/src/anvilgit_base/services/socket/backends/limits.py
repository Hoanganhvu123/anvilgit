"""socket.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketBackendsLimits:
    """Structured limits record for the socket backends subsystem."""

    key: str = "socket.backends.limits"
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


def build_socket_backends_limits(**overrides: object) -> SocketBackendsLimits:
    """Build a SocketBackendsLimits instance with optional metadata overrides."""
    return SocketBackendsLimits(metadata=dict(overrides))
