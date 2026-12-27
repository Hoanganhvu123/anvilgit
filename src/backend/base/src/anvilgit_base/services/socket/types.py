"""Domain value types for the AnvilGit socket service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SocketState(str, Enum):
    """Canonical lifecycle states for socket operations."""

    CONNECTING = "connecting"
    OPEN = "open"
    DRAINING = "draining"
    CLOSED = "closed"


SERVICE_CAPABILITIES: tuple[str, ...] = ("sse_stream", "topic_auth", "heartbeat")
SERVICE_METRICS: tuple[str, ...] = ("connections", "frames_sent", "drops")


@dataclass(slots=True)
class SocketSnapshot:
    """Point-in-time operational snapshot for socket."""

    service: str = "socket"
    layer: str = "realtime"
    state: SocketState = SocketState.CONNECTING
    active_items: int = 0
    counters: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "service": self.service,
            "layer": self.layer,
            "state": self.state.value,
            "active_items": self.active_items,
            "counters": dict(self.counters),
        }
