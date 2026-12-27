"""Exception classes for AnvilGit `mcp_protocol`."""

from __future__ import annotations


class McpProtocolError(Exception):
    """Raised when a `mcp_protocol` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "MCP_PROTOCOL_ERROR") -> None:
        super().__init__(message)
        self.code = code
