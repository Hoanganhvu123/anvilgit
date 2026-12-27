"""Native 64-tool MCP Server package for AnvilGit v1.0.0."""

from anvilgit_base.api.mcp.resources import MCP_RESOURCE_TEMPLATES, list_mcp_resources, read_mcp_resource
from anvilgit_base.api.mcp.router import router
from anvilgit_base.api.mcp.tools import MCP_TOOL_SPECS, invoke_mcp_tool, search_mcp_tools

__all__ = [
    "MCP_RESOURCE_TEMPLATES",
    "MCP_TOOL_SPECS",
    "invoke_mcp_tool",
    "list_mcp_resources",
    "read_mcp_resource",
    "router",
    "search_mcp_tools",
]
