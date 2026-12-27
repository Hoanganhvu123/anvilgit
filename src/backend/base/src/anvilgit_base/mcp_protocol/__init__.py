"""AnvilGit domain package `mcp_protocol`: MCP JSON-RPC 2.0 envelopes, tool catalogs, and scope guards."""

from .contracts import McpProtocolContract
from .exceptions import McpProtocolError
from .types import McpProtocolContext, McpProtocolRecord

SUBMODULES: tuple[str, ...] = ("rpc", "catalog", "schemas", "guards", "sessions", "resources", "prompts", "errors")

__all__ = [
    "McpProtocolContext",
    "McpProtocolContract",
    "McpProtocolError",
    "McpProtocolRecord",
    "SUBMODULES",
]
