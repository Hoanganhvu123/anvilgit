"""socket.policies.rules: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class SocketPoliciesRules:
    """Structured rules record for the socket policies subsystem."""

    key: str = "socket.policies.rules"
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


def build_socket_policies_rules(**overrides: object) -> SocketPoliciesRules:
    """Build a SocketPoliciesRules instance with optional metadata overrides."""
    return SocketPoliciesRules(metadata=dict(overrides))
