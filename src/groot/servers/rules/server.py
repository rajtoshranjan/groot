"""The rules server: the agent's only route to your calendar and mail.

The model never calls Google's tools. It calls these, which query the source,
apply the rulebook and return only what passes.
"""

from pathlib import Path
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer

from groot.domain.calendar import CalendarSource, HoldCalendar
from groot.domain.mail import MailSource
from groot.servers.rules.calendar_tools import register_calendar_tools
from groot.servers.rules.hold_tools import register_hold_tools
from groot.servers.rules.mail_tools import register_mail_tools


def build_server(
    *,
    tz: ZoneInfo,
    calendar: CalendarSource,
    mail: MailSource | None = None,
    rulebook_path: Path | None = None,
    holds: HoldCalendar | None = None,
) -> MCPServer:
    server = MCPServer(
        "rules",
        instructions="Your calendar and mail, filtered through your rulebook. Times are local.",
    )
    register_calendar_tools(server, calendar, tz)
    if mail is not None and rulebook_path is not None:
        register_mail_tools(server, mail, rulebook_path, tz)
    if holds is not None:
        register_hold_tools(server, holds, tz)
    return server
