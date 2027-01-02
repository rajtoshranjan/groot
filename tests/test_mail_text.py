import time

import pytest

from groot.domain.mail_text import (
    CODE_HIDDEN,
    bare_subject,
    hide_codes,
    readable,
    without_trail,
)
from groot.domain.text import LINK_REMOVED, page_of, strip_links

OWN = "Friday works for me.\n\nSam"
EARLIER = "> Can we meet on Friday?\n> Ariel"


# What a sender hid, and links


def test_what_nobody_sees_is_taken_out() -> None:
    # Arrange
    text = "Pay\u200b now\u00ad\u2060\ufeff.\r\n\u200c \u200c \u200c\r\nThanks\x00"

    # Act
    shown = readable(text)

    # Assert
    assert shown == "Pay now.\n\nThanks"


@pytest.mark.parametrize("text", ["नमस्ते क्\u200dष", "👩\u200d💻 done", "नहीं\u200cतो"])
def test_what_joins_letters_and_emoji_stays(text: str) -> None:
    # Act & Assert
    assert readable(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("See https://a.example/x?y=1 today", f"See {LINK_REMOVED} today"),
        ("Our site <https://a.example/x> is up", "Our site is up"),
        ("[Pay here](https://a.example/pay?d=secret)", "Pay here"),
        ("[![logo](https://a.example/i.png)](https://a.example)", "logo"),
        ("[wiki](https://en.example/X_(Y)) page", "wiki page"),
        ("https://a.example | https://b.example · www.c.example", LINK_REMOVED),
        ("[image: Logo] Hello [cid:image001.png@01D]", "Hello"),
        ("Sam <sam@example.com> wrote", "Sam <sam@example.com> wrote"),
        ("Mail sam@example.com<mailto:sam@example.com>", "Mail sam@example.com"),
    ],
)
def test_links_and_pictures_are_taken_out_and_their_words_stay(text: str, expected: str) -> None:
    # Act & Assert
    assert readable(text) == expected


def test_a_link_inside_a_link_is_gone_too() -> None:
    # Act
    text = strip_links("[![a](https://i.example/a)](https://l.example/b)")

    # Assert
    assert text == "a"


def test_a_table_keeps_its_columns() -> None:
    # Arrange
    table = "\tPaid  \tOwed\nAda\t\t120\nSee   https://a.example/x\t 1"

    # Act & Assert
    assert readable(table) == f"\tPaid\tOwed\nAda\t\t120\nSee {LINK_REMOVED}\t1"


def test_gaps_shrink_to_one_empty_line() -> None:
    # Act & Assert
    assert readable("One   \n\n \n\t\n\nTwo") == "One\n\nTwo"


# Codes to sign in with


@pytest.mark.parametrize(
    "text",
    [
        "Your verification code is:\n\n482913\n\nIt expires in 15 minutes.",
        "482 913 is your one-time password",
        "Use G-482913 as your security code.",
        "Enter K7QX2M to finish. This sign-in code works once.",
        "OTP for your payment: 482913",
        "482913 is your Instagram code. Don't share it.",
        "Your Uber code is 4829",
        "Your code: 482913",
        "code de vérification : 482913",
        "Ihr Sicherheitscode lautet 482913",
        "Tu código de verificación es 482913",
        "आपका ओटीपी 482913 है",
        "验证码 482913",
        "Here is your verification\ncode: 482913",
        "Tu código de\nverificación es 482913",
        "Verification code\t482913",
        "Verification\tcode\nAda\t482913",
        "Your one-time\n password is 482913",
        "Use code 482913 to log in.",
        "Use 482913 to sign in to Acme",
        "Enter 482 913 to verify your email address",
        "Log in with 482913",
        "To log in, use the code below.\n\n  4 8 2 9 1 3\n",
        "Your PIN is 4829",
        "Enter this code to sign in to your account:\n\n482913",
        "To verify your email address, type in this code:\n\n482 913",
        "When signing in, paste the following code: K7QX2M",
        "Here is your code:\n\n482913",
        "Your 6-digit code: 482913",
        "Your six-digit PIN\n482913",
        "482913\nis your Acme code",
        "Your temporary password is K7QX2M",
        "Password: K7QX2M!",
        "Your verification code is ABCDEF",
        "Your security code:\n\nABCDEF\n\nIt works for ten minutes.",
        "Your access code: ABCD-EFGH",
        "Your code is ABCD-EFGH",
        "Your confirmation code is below - enter it in your open browser window and we'll help "
        "you get signed in.\n\nABCD-EFGH",
        "Enter the code below to confirm it\u2019s you\n482913",
    ],
)
def test_a_code_to_sign_in_with_is_hidden(text: str) -> None:
    # Act
    shown = hide_codes(text)

    # Assert
    assert CODE_HIDDEN in shown
    for code in ("482913", "482 913", "4 8 2", "K7QX2M", "4829", "ABCD", "EFGH"):
        assert code not in shown


@pytest.mark.parametrize(
    "text",
    [
        "Your booking code is 482913",
        "Your confirmation code: K7QX2M",
        "PNR K7QX2M, seat 12A, 6:40",
        "Invoice 482913 is due on 2026-12-09",
        "Our PIN code is 560001",
        "The code review is at 1500 in room 4210",
        "Use the promo code SAVE20",
        "Use the promo code SAVE20 when you log in to your account",
        "Enter booking code K7QX2M to confirm your seat",
        "Your code works, and the code review of 4210 lines is done",
        "We use this code base for 12345 customers to sign in to their accounts",
        "Your code is great, thanks for the 2400 lines",
        "Enter the confirmation code K7QX2M to confirm your booking",
        "Your confirmation code is K7QX2M. Enter it at the gate",
        "Your flight code is AI2934, from gate 12",
        "Error code 50058 when users sign in",
        "Call 555 0134 to sign in to the event",
        "Meet 4210 people with 12 staff to sign in the guests",
        "Seats 1 2 3 4 are taken",
        "I forgot my password again, sorry",
        "The password is the usual one. See you at 18:30 in 4210",
        "PLEASE NOTE: THE OFFICE IS CLOSED ON FRIDAY",
    ],
)
def test_other_numbers_are_left_alone(text: str) -> None:
    # Act & Assert
    assert hide_codes(text) == text


def test_every_code_near_the_words_goes() -> None:
    # Act
    shown = hide_codes("Your passcode is 111222. Or use this passcode: 333444.")

    # Assert
    assert shown == f"Your passcode is {CODE_HIDDEN}. Or use this passcode: {CODE_HIDDEN}."


def test_half_a_code_is_never_left() -> None:
    # Arrange
    # The code lies across the end of where it is looked for.
    text = "passcode" + " x" * 78 + " 482913"

    # Act
    shown = hide_codes(text)

    # Assert
    assert shown.endswith(f" x {CODE_HIDDEN}")


# The earlier messages a reply carries


@pytest.mark.parametrize(
    "trail",
    [
        f"On Tue, Dec 8, 2026 at 2:30 PM Ariel <ariel@example.com> wrote:\n{EARLIER}",
        f"On Tue, Dec 8, 2026 at 2:30 PM Ariel\n<ariel@example.com>\nwrote:\n{EARLIER}",
        "On 8 Dec 2026, at 14:30, Ariel wrote:\n\nCan we meet on Friday?",
        f"Am 08.12.2026 um 14:30 schrieb Ariel:\n{EARLIER}",
        f"Le 8 déc. 2026 à 14:30, Ariel a écrit :\n{EARLIER}",
        f"El 8 dic 2026, a las 14:30, Ariel escribió:\n{EARLIER}",
        "8 \u0434\u0435\u043a. 2026 \u0433. \u0432 14:30 Ariel "
        f"\u043d\u0430\u043f\u0438\u0441\u0430\u043b(\u0430):\n{EARLIER}",
        "From: Ariel <ariel@example.com>\nSent: Tuesday, 8 December 2026 14:30\nTo: Sam\n"
        "Subject: Friday\n\nCan we meet on Friday?",
        "*From:* Ariel\n*Sent:* Tuesday\n\nCan we meet on Friday?",
        "Von: Ariel\nGesendet: Dienstag, 8. Dezember 2026\n\nKönnen wir?",
        "-----Original Message-----\nFrom: Ariel\n\nCan we meet on Friday?",
        EARLIER,
    ],
)
def test_a_reply_is_read_without_what_it_quotes(trail: str) -> None:
    # Act & Assert
    assert without_trail(f"{OWN}\n\n{trail}", "Re: Friday") == OWN


@pytest.mark.parametrize(
    "said",
    [
        f"On Tue, 8 Dec 2026 at 14:30, Ariel <ariel@example.com> wrote:\n{EARLIER}",
        f"On Tue, 8 Dec 2026 at 14:30, Ariel\n<ariel@example.com> wrote:\n{EARLIER}",
        f"On Tue, 8 Dec 2026 at 14:30, Ariel\n<ariel99@example.com> wrote:\nWhen?\n\n{EARLIER}",
        f"On Tue, 8 Dec 2026 at 14:30, Ariel\n<ariel@example.com>\nwrote:\n{EARLIER}",
        f"Am 08.12.2026 um 14:30 schrieb Ariel:\n{EARLIER}",
        f"Ariel, 8 Dec 2026, wrote:\n{EARLIER}",
    ],
)
@pytest.mark.parametrize(
    "own",
    [
        "Yes, approved.\nPlease send the contract today.",
        "Hi,\n\nYes, approved.\nWe meet at 10.",
        "Yes, as Sam said.",
        "On second thought, no.\nLet us wait until 2027.",
    ],
)
def test_what_stands_right_above_the_trail_is_kept(own: str, said: str) -> None:
    # Act & Assert
    assert without_trail(f"{own}\n{said}", "Re: Contract") == own


@pytest.mark.parametrize(
    ("text", "subject"),
    [
        # What was forwarded is what it is about.
        (f"FYI\n\nFrom: Ariel\nSent: Tuesday\n\n{EARLIER}", "Fwd: Friday"),
        ("FYI\n\n---------- Forwarded message ---------\nFrom: Ariel\nDate: Tue\n\nFriday?", ""),
        ("Begin forwarded message:\n\nFrom: Ariel\nDate: Tue\n\nFriday?", "Friday"),
        # Answers between the quoted lines mean nothing without them.
        ("> Friday?\nYes.\n> At nine?\nNo, ten.", "Re: Friday"),
        # Nothing of their own.
        (EARLIER, "Re: Friday"),
        ("As Ariel wrote:\nwe should meet.", "Friday"),
        ("From: the whole team\nThank you!", "Thanks"),
        ("Hello", "Hi"),
        ("", ""),
    ],
)
def test_what_is_not_a_trail_stays(text: str, subject: str) -> None:
    # Act & Assert
    assert without_trail(text, subject) == text


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Re: Friday", "friday"),
        ("RE: Fwd: AW: Friday  plan", "Friday plan"),
        ("Re[2]: Friday", "Friday"),
        ("", "Re:"),
    ],
)
def test_subjects_of_one_conversation_are_the_same(one: str, other: str) -> None:
    # Act & Assert
    assert bare_subject(one) == bare_subject(other)


@pytest.mark.parametrize("other", ["Friday lunch", "Research", "Reform: plan", ""])
def test_other_subjects_are_not(other: str) -> None:
    # Act & Assert
    assert bare_subject("Re: Friday") != bare_subject(other)


# Pages


def test_pages_end_between_paragraphs_and_lose_nothing() -> None:
    # Arrange
    text = "\n\n".join(f"Paragraph {n} " + "word " * 20 for n in range(40))

    # Act
    _, pages = page_of(text, 1, 1_000)
    parts = [page_of(text, page, 1_000)[0] for page in range(1, pages + 1)]

    # Assert
    assert pages > 4
    assert all(part.startswith("Paragraph") and len(part) <= 1_000 for part in parts)
    assert " ".join(" ".join(parts).split()) == " ".join(text.split())


@pytest.mark.parametrize(
    ("text", "page", "expected"),
    [
        ("", 1, ("", 1)),
        ("short", 1, ("short", 1)),
        ("short", 2, ("", 1)),
        ("short", 0, ("", 1)),
        ("x" * 25, 3, ("x" * 5, 3)),
        ("12345 78901", 2, ("78901", 2)),
    ],
)
def test_a_text_without_gaps_is_cut_anyway(text: str, page: int, expected: tuple[str, int]) -> None:
    # Act & Assert
    assert page_of(text, page, 10) == expected


# A text made to keep Groot busy


@pytest.mark.parametrize(
    "piece",
    [
        "[",
        "[x](",
        "otp ",
        "> ",
        "\n",
        "-",
        "On 1 \n",
        "\u200c\u200cx",
        "\u200d",
        "<https:",
        "[image:",
        " ",
        "1-",
        "From: ",
        "www.",
        "a ",
        "_",
        "your ",
        "your code: ",
        "1 is your ",
        "\u2060",
        "[link removed] ",
    ],
)
def test_a_hostile_text_is_cleaned_quickly(piece: str) -> None:
    # Arrange
    text = f"x{piece * (100_000 // len(piece))}x"
    started = time.perf_counter()

    # Act
    without_trail(readable(text))

    # Assert
    assert time.perf_counter() - started < 3
