"""Planning MCP transport package.

The public domain API lives in planning_adapter. Importing this package
registers the FastMCP server exports; it reads PORT, the non-secret MCP
transport allow-lists, and the concurrency/deadline settings at import and
opens no external connections.
"""

from .server import main, mcp, schedule_project

__all__ = ["main", "mcp", "schedule_project"]
