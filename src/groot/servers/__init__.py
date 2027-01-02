"""Groot's own MCP servers.

The SDK logs each refusal with its text, which may hold what was asked for: a web address,
the words looked for, what the screen shows. Groot's logs hold names and times only, and the
loop already writes those for every call. So that line is left out wherever a server runs,
in a process of its own or inside the service's.
"""

import logging

logging.getLogger("mcp.server.mcpserver.server").setLevel(logging.WARNING)
