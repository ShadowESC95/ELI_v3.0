"""Model Context Protocol integration.

``client``: ELI as an MCP host, gaining tools from configured servers.
``server``: ELI's own actions exposed to other MCP clients.
Transport is stdio only: nothing here opens a socket.
"""
from __future__ import annotations

__all__ = ["client", "server"]
