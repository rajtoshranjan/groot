"""The memory server: the only way the assistant can add to profile.md.

`remember` is registered as a write that only runs in a clean run: the loop
refuses it outright once a run has read mail or invites, and otherwise turns
it into a proposal you confirm. Nothing read from mail can become memory.
"""

from datetime import date
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from groot.domain.text import strip_links

LEARNED_HEADING = "## Learned (approved by you)"
FACT_LIMIT = 300


def build_server(profile_path: Path) -> MCPServer:
    server = MCPServer("memory", instructions="Facts the user approved, in profile.md.")

    @server.tool()
    def remember(fact: str) -> str:
        """Propose adding one fact the user told you about themselves to their profile.

        Use only for facts from the user's own message, such as "Ariel is my
        manager". Needs the user's confirmation.
        """
        clean = strip_links(" ".join(fact.split()))
        if not clean:
            raise ToolError("fact must not be empty")
        if len(clean) > FACT_LIMIT:
            raise ToolError(f"a fact may be at most {FACT_LIMIT} characters")
        append_fact(profile_path, clean, date.today())
        return f"Added to profile: {clean}"

    return server


def append_fact(path: Path, fact: str, today: date) -> None:
    text = path.read_text() if path.exists() else "# Profile\n"
    if LEARNED_HEADING not in text:
        text = text.rstrip() + f"\n\n{LEARNED_HEADING}\n"
    path.write_text(text.rstrip() + f"\n- {fact} (added {today.isoformat()})\n")
