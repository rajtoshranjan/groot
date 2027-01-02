"""Opening a whole message, its conversation or a file that came with it."""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from mcp import Client

from groot.domain.text import LINK_REMOVED
from groot.servers.rules import read_tools
from groot.servers.rules.server import build_server
from groot.servers.rules.sources import FixtureCalendarSource
from groot.tools.hub import ToolHub
from tests.conftest import FIXTURE, IST, RULEBOOK_EXAMPLE, rules_server, shipped_spec
from tests.files import docx, pdf, xlsx
from tests.google_mail import Mailbox

pytestmark = pytest.mark.anyio


def ago(days: float) -> str:
    return (datetime.now(IST) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


class Mail:
    """The rules server over the stand-in Gmail, with the example rulebook."""

    def __init__(self, box: Mailbox, rulebook: Path = RULEBOOK_EXAMPLE) -> None:
        self._server = build_server(
            tz=IST,
            calendar=FixtureCalendarSource(FIXTURE, IST),
            mail=box.source,
            rulebook_path=rulebook,
            sender=box.sender,
        )

    async def __call__(self, tool: str, **arguments: Any) -> dict[str, Any]:
        failed, text = await self._ask(tool, arguments)
        assert not failed, text
        answer: dict[str, Any] = json.loads(text)
        return answer

    async def refusal(self, tool: str, **arguments: Any) -> str:
        failed, text = await self._ask(tool, arguments)
        assert failed, text
        return text

    async def _ask(self, tool: str, arguments: dict[str, Any]) -> tuple[bool, str]:
        async with Client(self._server) as client:
            result = await client.call_tool(tool, arguments)
        return result.is_error, "".join(getattr(b, "text", "") for b in result.content)


@pytest.fixture
def box(tmp_path: Path) -> Mailbox:
    return Mailbox(tmp_path)


@pytest.fixture
def mail(box: Mailbox) -> Mail:
    return Mail(box)


# The demo mail, without an account


async def demo(**arguments: Any) -> tuple[bool, Any]:
    async with Client(rules_server()) as client:
        result = await client.call_tool("read_mail", arguments)
    text = "".join(getattr(block, "text", "") for block in result.content)
    return result.is_error, text if result.is_error else json.loads(text)


async def test_a_message_is_read_whole_with_what_came_with_it() -> None:
    # Act
    _, message = await demo(id="m-ariel-budget")

    # Assert
    assert message["from"] == "Ariel <ariel@example.com>"
    assert message["to"] == ["you@example.com"]
    assert message["cc"] == ["Sam <sam@example.com>"]
    assert "Travel went up to 42,000" in message["text"]
    assert LINK_REMOVED in message["text"]
    assert message["attachments"] == ["Q1 budget.csv"]
    assert "pages" not in message


async def test_the_text_of_an_attachment_is_read() -> None:
    # Act
    _, file = await demo(id="m-ariel-budget", attachment="q1 budget.csv")

    # Assert
    assert file["attachment"] == "Q1 budget.csv"
    assert "Travel,30000,42000" in file["text"]


async def test_a_conversation_is_read_from_its_start() -> None:
    # Act
    _, thread = await demo(id="m-sam-review", thread=True)

    # Assert
    assert [m["id"] for m in thread["messages"]] == ["m-sam-first", "m-sam-review"]
    # What the second quotes of the first isn't said twice.
    assert "corner room" not in thread["messages"][1]["text"]


@pytest.mark.parametrize(
    ("mail_id", "why"),
    [("m-otp", "code or a password"), ("m-newsletter", "promotions"), ("nobody", "no message")],
)
async def test_what_the_rules_keep_back_cannot_be_opened_by_its_id(mail_id: str, why: str) -> None:
    # Act
    is_error, text = await demo(id=mail_id)

    # Assert
    assert is_error
    assert why in text
    assert "482913" not in text


# A whole message, from Gmail


async def test_what_a_message_hides_never_gets_through(box: Mailbox, mail: Mail) -> None:
    # Arrange
    box.add(
        "m1",
        "Re\u200bport for https://a.example/s",
        "Hi\u200b,\n\n\n\nsee https://a.example/x?d=1\nYour login code is 482913.",
        addressDisplayNames=[
            {"emailAddress": "sam@example.com", "displayName": "Sam https://b.example"}
        ],
    )

    # Act
    message = await mail("read_mail", id="m1")

    # Assert
    assert message["subject"] == f"Report for {LINK_REMOVED}"
    assert message["from"] == f"Sam {LINK_REMOVED} <sam@example.com>"
    assert message["text"] == (f"Hi,\n\nsee {LINK_REMOVED}\nYour login code is [code hidden].")


async def test_what_a_single_message_quotes_is_told_apart(box: Mailbox, mail: Mail) -> None:
    # Arrange
    box.add("m1", "Re: Friday", "Yes.\n\nOn 8 Dec 2026 Ariel wrote:\n> Friday?")

    # Act
    message = await mail("read_mail", id="m1")

    # Assert
    assert message["text"] == (
        f"Yes.\n\n{read_tools.EARLIER}\nOn 8 Dec 2026 Ariel wrote:\n> Friday?"
    )


async def test_a_long_message_comes_a_page_at_a_time(box: Mailbox, mail: Mail) -> None:
    # Arrange
    box.add("m1", "Minutes", "\n\n".join(f"Point {n}. " + "word " * 50 for n in range(100)))

    # Act
    first = await mail("read_mail", id="m1")
    last = await mail("read_mail", id="m1", page=first["pages"])
    beyond = await mail.refusal("read_mail", id="m1", page=first["pages"] + 1)

    # Assert
    assert first["page"] == 1
    assert len(first["text"]) <= read_tools.PAGE_CHARS
    assert "Point 99." in last["text"]
    # Who it is from is said once.
    assert "subject" not in last
    assert "no page" in beyond


async def test_a_crowd_of_recipients_is_counted(box: Mailbox, mail: Mail) -> None:
    # Arrange
    box.add("m1", "All hands", "Hi", toRecipients=[f"p{n}@example.com" for n in range(300)])

    # Act
    message = await mail("read_mail", id="m1")

    # Assert
    assert len(message["to"]) == 21
    assert message["to"][-1] == "and 280 more"


async def test_a_message_from_another_year_says_which(box: Mailbox, mail: Mail) -> None:
    # Arrange
    box.add("m1", "Old", "Hi", date="2019-03-04T05:00:00Z")

    # Act
    message = await mail("read_mail", id="m1")

    # Assert
    assert message["received"] == "04 Mar 2019 10:30"


async def test_a_message_without_text_or_subject_is_still_a_message(
    box: Mailbox, mail: Mail
) -> None:
    # Arrange
    box.messages.append({"id": "m1", "threadId": "t", "date": "2026-12-09T03:10:00Z"})

    # Act
    message = await mail("read_mail", id="m1")
    thread = await mail("read_mail", id="m1", thread=True)

    # Assert
    assert message["text"] == ""
    assert "attachments" not in message
    assert len(thread["messages"]) == 1


@pytest.mark.parametrize("bad", ["../labels", "a b", "", "m1?format=raw", "x" * 300])
async def test_an_id_that_is_none_is_not_sent_to_google(box: Mailbox, mail: Mail, bad: str) -> None:
    # Act
    await mail.refusal("read_mail", id=bad)

    # Assert
    assert box.calls == []


async def test_google_saying_no_is_passed_on(mail: Mail) -> None:
    # Act & Assert
    assert "not found" in await mail.refusal("read_mail", id="gone")


# Conversations


async def test_a_conversation_leaves_out_what_the_rules_drop(box: Mailbox, tmp_path: Path) -> None:
    # Arrange
    rulebook = tmp_path / "rules.toml"
    rulebook.write_text('[[mail]]\nname = "bots"\naction = "ignore"\nsenders = ["bot@x.example"]')
    box.add("m3", "Re: Plan", "Third", thread="t", hours_ago=1)
    box.add("m1", "Plan", "First", thread="t", hours_ago=9)
    box.add("m2", "Re: Plan", "Ticket closed", thread="t", hours_ago=5, sender="bot@x.example")
    box.add("m4", "Re: Plan", "Half written", thread="t", hours_ago=0, labels=["DRAFT"])
    box.add("other", "Lunch", "Elsewhere")

    # Act
    thread = await Mail(box, rulebook)("read_mail", id="m3", thread=True)

    # Assert
    assert [m["text"] for m in thread["messages"]] == ["First", "Third"]
    assert thread["hidden_by_rules"] == {"bots": 1}


async def test_a_long_conversation_has_pages_and_no_message_is_split(
    box: Mailbox, mail: Mail
) -> None:
    # Arrange
    for n in range(12):
        box.add(f"m{n}", "Re: Plan", f"Number {n}. " + "word " * 600, thread="t", hours_ago=20 - n)
    box.add("m12", "Re: Plan", "word " * 2_000, thread="t", hours_ago=1)

    # Act
    first = await mail("read_mail", id="m5", thread=True)
    pages = [
        await mail("read_mail", id="m5", thread=True, page=page)
        for page in range(1, first["pages"] + 1)
    ]

    # Assert
    messages = [m for page in pages for m in page["messages"]]
    assert [m["id"] for m in messages] == [f"m{n}" for n in range(13)]
    # One that is very long says there is more: its own id gives all of it.
    assert [m["id"] for m in messages if m.get("cut")] == ["m12"]


# Attachments


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("plan.pdf", pdf("Move to Pune in March"), "Move to Pune"),
        ("plan.docx", docx("Move to Pune", "See https://a.example/x"), f"See {LINK_REMOVED}"),
        ("plan.xlsx", xlsx({"Plan": '<row><c t="str"><v>Pune</v></c></row>'}), "Plan\nPune"),
        # Small enough to come along with the message.
        ("a.txt", b"Pune", "Pune"),
        ("codes.txt", b"Your recovery passcode: 482913", "[code hidden]"),
    ],
)
async def test_attachments_of_the_usual_kinds_are_read(
    box: Mailbox, mail: Mail, name: str, data: bytes, expected: str
) -> None:
    # Arrange
    box.add("m1", "Plan", "Attached.", files=[("photo.png", b"\x89PNG\x00" * 9), (name, data)])

    # Act
    file = await mail("read_mail", id="m1", attachment=name)

    # Assert
    assert expected in file["text"]
    # Only ever read from Gmail itself.
    assert all(ask.startswith("GET gmail.googleapis.com/") for ask in box.asked)


async def test_two_files_of_one_name_can_be_told_apart(box: Mailbox, mail: Mail) -> None:
    # Arrange
    files = [("notes.txt", b"the first one of them"), ("notes.txt", b"the second one of them")]
    box.add("m1", "Notes", "Two.", files=files)

    # Act
    message = await mail("read_mail", id="m1")
    second = await mail("read_mail", id="m1", attachment="notes.txt (2)")

    # Assert
    assert message["attachments"] == ["notes.txt", "notes.txt (2)"]
    assert second["text"] == "the second one of them"


async def test_a_file_is_read_by_what_it_is_however_its_name_is_shown(
    box: Mailbox, mail: Mail
) -> None:
    # Arrange
    long = f"{'Minutes of the meeting ' * 8}.docx"
    sheet = xlsx({"S": '<row><c r="A1"><v>1</v></c><c r="C1"><v>3</v></c></row>'})
    files = [("a.pdf", pdf("One")), ("a.pdf", pdf("Two")), (long, docx("Three")), ("b.xlsx", sheet)]
    box.add("m1", "Files", "Four.", files=files)
    shown = (await mail("read_mail", id="m1"))["attachments"]

    # Act
    texts = [(await mail("read_mail", id="m1", attachment=name))["text"] for name in shown]

    # Assert
    assert shown[1] == "a.pdf (2)"
    assert not shown[2].endswith(".docx")
    assert texts == ["One", "Two", "Three", "S\n1\t\t3"]


async def test_part_of_a_name_is_enough_when_it_is_the_only_one(box: Mailbox, mail: Mail) -> None:
    # Arrange
    box.add("m1", "CV", files=[("Ariel CV final.txt", b"Senior engineer in Pune"), ("b.txt", b"b")])

    # Act
    file = await mail("read_mail", id="m1", attachment="cv final")
    unclear = await mail.refusal("read_mail", id="m1", attachment=".txt")

    # Assert
    assert file["attachment"] == "Ariel CV final.txt"
    assert "Ariel CV final.txt, b.txt" in unclear


async def test_a_file_whose_name_says_something_is_shown_safely(box: Mailbox, mail: Mail) -> None:
    # Arrange
    name = "see https://a.example/x\u200b now.txt"
    box.add("m1", "Hi", files=[(name, b"what is in the file"), ("", b"and one with no name")])

    # Act
    message = await mail("read_mail", id="m1")
    file = await mail("read_mail", id="m1", attachment=message["attachments"][0])

    # Assert
    assert message["attachments"] == [f"see {LINK_REMOVED} now.txt", "unnamed"]
    assert file["text"] == "what is in the file"


@pytest.mark.parametrize(
    ("name", "why"),
    [("photo.png", "kind of file"), ("broken.pdf", "could not be read"), ("none.pdf", "it has")],
)
async def test_a_file_that_cannot_be_read_says_why(
    box: Mailbox, mail: Mail, name: str, why: str
) -> None:
    # Arrange
    junk = b"\x89PNG\x00\xff" * 9
    box.add("m1", "Hi", files=[("photo.png", junk), ("broken.pdf", junk)])

    # Act & Assert
    assert why in await mail.refusal("read_mail", id="m1", attachment=name)


async def test_a_message_without_files_says_so(box: Mailbox, mail: Mail) -> None:
    # Arrange
    box.add("m1", "Hi", "Hello")

    # Act & Assert
    assert "it has none" in await mail.refusal("read_mail", id="m1", attachment="a.pdf")


async def test_a_huge_file_is_not_fetched(
    box: Mailbox, mail: Mail, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.setattr(read_tools, "FILE_BYTES", 1_000_000)
    box.add("m1", "Video", files=[("all.txt", b"word " * 300_000)])

    # Act
    why = await mail.refusal("read_mail", id="m1", attachment="all.txt")

    # Assert
    assert "over 1 MB" in why
    assert len(box.asked) == 1


@pytest.mark.parametrize(
    ("refusal", "why"),
    [
        (
            httpx2.Response(403, json={"error": {"message": "Gmail API has not been used"}}),
            "Gmail API has not been used",
        ),
        (httpx2.Response(500, text="<html>"), "Gmail: 500"),
        (httpx2.Response(200, text="not json"), "Gmail: 200"),
        (httpx2.ConnectError("offline"), "can't be reached"),
    ],
)
async def test_gmail_refusing_a_file_is_told_in_words(
    box: Mailbox, mail: Mail, refusal: httpx2.Response | httpx2.HTTPError, why: str
) -> None:
    # Arrange
    box.add("m1", "Hi", files=[("a.txt", b"text")])
    box.refusal = refusal

    # Act & Assert
    assert why in await mail.refusal("read_mail", id="m1", attachment="a.txt")


async def test_a_file_that_takes_too_long_is_given_up(
    box: Mailbox, mail: Mail, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.setattr(read_tools, "FILE_SECONDS", 0)
    box.add("m1", "Hi", files=[("a.txt", b"text")])

    # Act & Assert
    assert "too long" in await mail.refusal("read_mail", id="m1", attachment="a.txt")


# Looking for something


async def test_words_are_looked_for_a_year_back_and_only_in_the_inbox(
    box: Mailbox, mail: Mail
) -> None:
    # Arrange
    box.add("m1", "Lease", "The rent is due", hours_ago=24 * 200)
    box.add("m2", "Lunch", "Pizza?")

    # Act
    found = await mail("mail_digest", since=ago(300), query="rent")

    # Assert
    assert [m["id"] for m in found["messages"]] == ["m1"]
    (_, asked) = box.calls[0]
    assert asked["query"].startswith("in:inbox after:")
    assert asked["query"].endswith(" (rent)")


@pytest.mark.parametrize(
    ("query", "sent"),
    [
        ("rent) OR in:trash (", "(rent OR in:trash)"),
        ("{from:a from:b}", "(from:a from:b)"),
        ('"rent due', "(rent due)"),
        ('"rent due" has:attachment', '("rent due" has:attachment)'),
    ],
)
async def test_a_query_cannot_lead_out_of_the_inbox(
    box: Mailbox, mail: Mail, query: str, sent: str
) -> None:
    # Act
    await mail("mail_digest", since=ago(30), query=query)

    # Assert
    assert box.calls[0][1]["query"].endswith(f" {sent}")


@pytest.mark.parametrize(
    ("days", "query", "why"),
    [(20, "", "14 days"), (20, " () ", "14 days"), (400, "rent", "a year"), (1, "a" * 201, "200")],
)
async def test_looking_further_than_allowed_is_refused(
    box: Mailbox, mail: Mail, days: int, query: str, why: str
) -> None:
    # Act
    text = await mail.refusal("mail_digest", since=ago(days), query=query)

    # Assert
    assert why in text
    assert box.calls == []


async def test_the_rules_hold_for_what_is_found(box: Mailbox, mail: Mail) -> None:
    # Arrange
    box.add("m1", "482913 is your Bank code", "rent")
    box.add("m2", "Sign-in", "Your sign-in code is 482913, for rent")

    # Act
    found = await mail("mail_digest", since=ago(30), query="rent")

    # Assert
    assert found["hidden_by_rules"] == {"sensitive": 1}
    assert "482913" not in json.dumps(found)


async def test_looking_up_by_id_still_goes_by_the_subject(box: Mailbox, mail: Mail) -> None:
    # Arrange
    box.add("m1", "Your verification code", "482913")

    # Act
    found = await mail("mail_lookup", message_ids=["m1"])

    # Assert
    assert found["messages"][0]["verdict"] == "ignore"


# Answering in a conversation


def answer(**changes: Any) -> dict[str, Any]:
    return {
        "to": ["sam@example.com"],
        "subject": "Re: Friday",
        "body": "Yes.",
        "reply_to": "m1",
    } | changes


@pytest.mark.parametrize("subject", ["Friday", "Re: Friday", "RE: friday "])
async def test_an_answer_stays_in_its_conversation(box: Mailbox, mail: Mail, subject: str) -> None:
    # Arrange
    box.add("m1", "Friday", "Can you?")

    # Act
    await mail("send_email", **answer(subject=subject, cc=["ariel@example.com"]))

    # Assert
    assert box.calls == [
        (
            "reply",
            {
                "messageId": "m1",
                "to": ["sam@example.com"],
                "cc": ["ariel@example.com"],
                "body": "Yes.",
                "replyAll": False,
                "includeSignature": False,
            },
        )
    ]


async def test_an_answer_names_its_conversation_as_the_user_was_shown_it(
    box: Mailbox, mail: Mail
) -> None:
    # Arrange: the list leaves out the link, and so does the card.
    box.add("m1", "Friday  at https://acme.example/room?k=1", "Can you?")
    shown = (await mail("read_mail", id="m1"))["subject"]

    # Act
    await mail("send_email", **answer(subject=f"Re: {shown}"))

    # Assert
    assert "acme.example" not in shown
    assert [name for name, _ in box.calls] == ["reply"]


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"subject": "Lunch"}, "'Friday'"),
        ({"reply_to": "otp"}, "code or a password"),
        ({"reply_to": "gone"}, "not found"),
    ],
)
async def test_an_answer_to_something_else_is_not_sent(
    box: Mailbox, mail: Mail, changes: dict[str, str], why: str
) -> None:
    # Arrange
    box.add("m1", "Friday", "Can you?")
    box.add("otp", "Your login code", "482913")

    # Act
    text = await mail.refusal("send_email", **answer(**changes))

    # Assert
    assert why in text
    assert box.calls == []


# Turning it off


async def test_with_whole_mail_off_there_is_only_the_list(box: Mailbox) -> None:
    # Arrange
    server = build_server(
        tz=IST,
        calendar=FixtureCalendarSource(FIXTURE, IST),
        mail=box.source,
        rulebook_path=RULEBOOK_EXAMPLE,
        whole_mail=False,
    )

    # Act
    async with Client(server) as client:
        tools = {t.name: t.description or "" for t in (await client.list_tools()).tools}

    # Assert
    assert "read_mail" not in tools
    assert "read_mail" not in tools["mail_digest"]
    assert "never the full text" in tools["mail_digest"]


async def test_a_message_read_whole_counts_as_other_peoples_text() -> None:
    # Arrange
    spec = shipped_spec("rules")

    # Act
    async with ToolHub([(spec, rules_server())]) as hub:
        tool = hub.get("rules__read_mail")

    # Assert
    assert tool is not None
    assert tool.permission.value == "read"
    assert spec.untrusted_content


# What Google says reaches whoever asked


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (lambda _: httpx2.Response(400, json={"error": "invalid_grant"}), "sign-in has ended"),
        (lambda _: httpx2.Response(503, text="later"), "503"),
    ],
)
async def test_a_sign_in_that_ended_is_said(
    box: Mailbox,
    mail: Mail,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    answer: Callable[[httpx2.Request], httpx2.Response],
    why: str,
) -> None:
    # Arrange
    box.add("m1", "Hi")
    token = tmp_path / "google-token.json"
    token.write_text(json.dumps({"refresh_token": "r", "expires_at": 0}))
    client = httpx2.AsyncClient
    monkeypatch.setattr(
        "groot.integrations.google.oauth.httpx2.AsyncClient",
        lambda **_: client(transport=httpx2.MockTransport(answer)),
    )

    # Act
    text = await mail.refusal("read_mail", id="m1")

    # Assert
    assert why in text
