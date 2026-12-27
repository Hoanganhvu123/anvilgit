"""socket.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketPoliciesWaivers:
    """Structured waivers record for the socket policies subsystem."""

    key: str = "socket.policies.waivers"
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


def build_socket_policies_waivers(**overrides: object) -> SocketPoliciesWaivers:
    """Build a SocketPoliciesWaivers instance with optional metadata overrides."""
    return SocketPoliciesWaivers(metadata=dict(overrides))
