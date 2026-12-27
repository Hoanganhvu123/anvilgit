"""Domain value types for the AnvilGit mcp_hub service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class McpHubState(str, Enum):
    """Canonical lifecycle states for mcp_hub operations."""

    REGISTERED = "registered"
    INVOKING = "invoking"
    COMPLETED = "completed"
    REJECTED = "rejected"


SERVICE_CAPABILITIES: tuple[str, ...] = ("tool_schema", "scope_check", "rate_cap")
SERVICE_METRICS: tuple[str, ...] = ("mcp_calls", "mcp_denied", "tool_latency_ms")


@dataclass(slots=True)
class McpHubSnapshot:
    """Point-in-time operational snapshot for mcp_hub."""

    service: str = "mcp_hub"
    layer: str = "agent"
    state: McpHubState = McpHubState.REGISTERED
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
