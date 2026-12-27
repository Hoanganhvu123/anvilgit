"""Abstract contract for mcp_hub service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import McpHubSnapshot, McpHubState


class McpHubBase(ABC):
    """Protocol base class for AnvilGit mcp_hub (agent)."""

    name: str = "mcp_hub"
    layer: str = "agent"

    @abstractmethod
    def current_state(self) -> McpHubState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> McpHubSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
