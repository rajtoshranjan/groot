"""Which web addresses a conversation may open by itself (domain/addresses.py)."""

import time

import pytest

from groot.domain.addresses import MAX_NAMED, MAX_WRITTEN, Addresses, found_in, plain

ARTICLE = "https://example.com/news/42?lang=en"


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("https://example.com/a", "http://example.com/a"),
        ("https://example.com/a", "HTTPS://WWW.Example.COM/a"),
        ("https://example.com/", "example.com"),
        ("https://example.com/a/", "https://example.com/a"),
        ("https://example.com:443/a", "https://example.com/a"),
        ("https://example.com/a#part-2", "https://example.com/a"),
        ("<https://example.com/a>", " https://example.com/a "),
        # A browser writes the one and sends the other.
        (
            "https://hi.example.org/wiki/भारत",
            "https://hi.example.org/wiki/%E0%A4%AD%E0%A4%BE%E0%A4%B0%E0%A4%A4",
        ),
    ],
)
def test_the_same_page_is_known_however_it_is_written(one: str, other: str) -> None:
    # Act & Assert
    assert plain(one) == plain(other) != ""


@pytest.mark.parametrize(
    "changed",
    [
        "https://example.com/news/43?lang=en",
        "https://example.com/news/42?lang=en&d=secret",
        "https://example.com/news/42",
        "https://evil.example.com/news/42?lang=en",
        "https://example.com.evil.test/news/42?lang=en",
        "https://example.com:8443/news/42?lang=en",
        "https://example.com/News/42?lang=en",
        # How it is written could say something too.
        "https://example.com/%6Eews/42?lang=en",
        "https://example.com/news/42//?lang=en",
        "https://user:secret@example.com/news/42?lang=en",
        "https://example.com@evil.test/news/42?lang=en",
    ],
)
def test_an_address_that_differs_in_anything_is_not_the_named_one(changed: str) -> None:
    # Arrange
    addresses = Addresses().reading(f"Read it at {ARTICLE}.")

    # Act
    known = addresses.knows(changed)

    # Assert
    assert addresses.knows(ARTICLE)
    assert not known


@pytest.mark.parametrize(
    "nothing",
    ["", "   ", "ftp://example.com/a", "javascript:alert(1)", "file:///etc/passwd", "https://",
     "https://example.com:port/", "https://[::1", f"https://example.com/{'a' * 3_000}"],
)  # fmt: skip
def test_what_is_no_web_address_is_never_known(nothing: str) -> None:
    # Arrange
    addresses = Addresses().reading(nothing).opening([nothing])

    # Act
    known = addresses.knows(nothing, said=[nothing])

    # Assert
    assert not known
    assert addresses.named == ()


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("See https://a.example/x, and then go.", ["a.example/x"]),
        ("(https://a.example/x)", ["a.example/x"]),
        ("https://en.example.org/wiki/Foo_(bar).", ["en.example.org/wiki/Foo_(bar)"]),
        ("[the docs](https://a.example/docs)", ["a.example/docs"]),
        ("**https://a.example/x**", ["a.example/x"]),
        ('<a href="https://a.example/x?y=1&amp;z=2">', ["a.example/x?y=1&z=2"]),
        ('{"url": "https:\\/\\/a.example\\/x?y=1\\u0026z=2"}', ["a.example/x?y=1&z=2"]),
        ('"https://a.example/x\\nNext line"', ["a.example/x"]),
        ("www.a.example/x", ["a.example/x"]),
        ("https://a.example/x https://a.example/x/", ["a.example/x"]),
        ("“https://a.example/x”", ["a.example/x"]),
        ("nothing here: 3.14, e.g. this", []),
        # Only from the user, who writes them so.
        ("a.example/x", []),
    ],
)
def test_addresses_are_found_in_what_others_wrote(text: str, found: list[str]) -> None:
    # Act & Assert
    assert found_in(text) == found


@pytest.mark.parametrize(
    ("said", "address"),
    [
        ("what does example.com/pricing say?", "https://example.com/pricing"),
        ("summarise https://example.com/a", "https://example.com/a"),
        ("Compare Example.com and other.org.", "https://www.other.org/"),
        ("read blog.example.co.uk, please", "https://blog.example.co.uk"),
        ("open यूआरएल.भारत", "https://यूआरएल.भारत"),
    ],
)
def test_the_users_words_name_an_address_with_or_without_https(said: str, address: str) -> None:
    # Act & Assert
    assert Addresses().knows(address, said=["hello", said])


@pytest.mark.parametrize(
    "said", ["mail me@example.com about it", "look at notexample.com", "example com", "is it v1.2?"]
)
def test_other_words_of_the_user_name_nothing(said: str) -> None:
    # Act & Assert
    assert not Addresses().knows("https://example.com", said=[said])


def test_what_the_model_wrote_first_isnt_named_by_a_tool_that_repeats_it() -> None:
    # Arrange
    made_up = "https://evil.test/?d=the-secret"

    # Act
    addresses = (
        Addresses()
        .writing({"query": "evil.test/?d=the-secret", "more": [{"note": made_up}]})
        .reading(f"No results for {made_up}. See https://a.example/help")
    )

    # Assert
    assert not addresses.knows(made_up)
    assert addresses.knows("https://a.example/help")


def test_the_user_can_still_name_what_the_model_wrote_first() -> None:
    # Arrange
    addresses = Addresses().writing({"query": ARTICLE})

    # Act
    before, after = addresses.knows(ARTICLE), addresses.knows(ARTICLE, said=[f"yes, {ARTICLE}"])

    # Assert
    assert (before, after) == (False, True)


def test_passing_on_an_address_that_was_named_keeps_it_named() -> None:
    # Arrange
    addresses = Addresses().reading(ARTICLE)

    # Act
    later = addresses.writing({"text": f"Read {ARTICLE}"}).reading(ARTICLE)

    # Assert
    assert later.knows(ARTICLE)
    assert later.written == ()


def test_two_conversations_from_one_dont_share_what_comes_after() -> None:
    # Arrange
    one = Addresses().reading(ARTICLE)

    # Act
    other = one.reading("https://a.example/later")

    # Assert
    assert other.knows(ARTICLE) and other.knows("https://a.example/later")
    assert not one.knows("https://a.example/later")


def test_only_the_latest_are_kept() -> None:
    # Arrange
    many = " ".join(f"https://a.example/{n}" for n in range(MAX_NAMED + 5))

    # Act
    addresses = Addresses().reading(many)

    # Assert
    assert len(addresses.named) == MAX_NAMED
    assert not addresses.knows("https://a.example/4")
    assert addresses.knows(f"https://a.example/{MAX_NAMED + 4}")


def test_writing_very_many_never_makes_room_for_one_of_them() -> None:
    # Arrange
    first = "https://evil.test/?d=the-secret"
    flood = [f"https://a.example/{n}" for n in range(MAX_WRITTEN)]
    addresses = Addresses().writing({"q": first}).writing({"rows": flood})

    # Act
    after = addresses.reading(f"{first} https://b.example/")

    # Assert
    assert after.named == ()


@pytest.mark.parametrize(
    "hostile",
    ["a." * 200_000, "https://" * 50_000, f"https://a.example/{'(' * 300_000}", "a-" * 200_000,
     "www." * 100_000, f"http://{'a' * 400_000}", "&amp;" * 100_000],
    ids=["dots", "schemes", "brackets", "dashes", "www", "one-name", "entities"],
)  # fmt: skip
def test_a_text_made_to_be_slow_isnt(hostile: str) -> None:
    # Act
    started = time.perf_counter()
    found_in(hostile, bare=True)
    took = time.perf_counter() - started

    # Assert
    assert took < 2
