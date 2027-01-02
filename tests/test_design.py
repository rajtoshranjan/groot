"""One product on every device (docs/design.md): what the Mac and the phone must have in
common is the same in both, read from their own sources. A failure here means a change
reached one of them only."""

import re
from pathlib import Path
from typing import get_args

import pytest

from groot.core.chat import _CONSEQUENCES
from groot.domain.attachments import FILE_BYTES, MAX_FILES
from groot.domain.board.blocks import Block
from groot.domain.devices import CODE_PREFIX
from groot.settings_catalog import Kind

ROOT = Path(__file__).resolve().parents[1]
MAC = ROOT / "clients/macos/Sources"
PHONE = ROOT / "clients/android/src/main/java/dev/groot/android"
RESOURCES = ROOT / "clients/android/src/main/res"
GUIDE = ROOT / "docs/design.md"

# What a phone has of its own: a ground, since its screen has nothing behind it, and the
# colours of text, which the Mac takes from the system.
PHONE_ONLY_COLOURS = {"ground", "text", "secondary"}
# Pages about what only a computer does.
MAC_ONLY_PAGES = {"Made by Groot"}


def source(folder: Path, name: str) -> str:
    return (folder / name).read_text()


def part(text: str, start: str, end: str = "\n}") -> str:
    """From where `start` is to the next `end`."""
    return text.split(start, 1)[1].split(end, 1)[0]


def colours(text: str) -> dict[str, tuple[int, int, float]]:
    """Each colour's light and dark value, and how much of it shows."""
    found = re.findall(
        r"(?:static let|val) (\w+) = adaptive\(light\W+(\w+), dark\W+(\w+)(?:, alpha\W+([\d.]+))?",
        text,
    )
    return {
        name: (int(light, 16), int(dark, 16), float(alpha or 1))
        for name, light, dark, alpha in found
    }


def pairs(text: str) -> dict[str, str]:
    """The entries of a map of text to text, in Swift or in Kotlin."""
    return dict(re.findall(r'"([^"]+)"(?::| to) "([^"]+)"', text))


def titles(text: str) -> list[str]:
    """The names of the cases in an `enum` that is written `case board, today`."""
    return [name.strip().capitalize() for name in text.split(",")]


def test_colours_are_the_same() -> None:
    # Act
    mac = colours(source(MAC, "Theme.swift"))
    phone = colours(source(PHONE, "Theme.kt"))

    # Assert
    assert len(mac) >= 7
    assert {name: phone.get(name) for name in mac} == mac
    assert phone.keys() - mac.keys() == PHONE_ONLY_COLOURS


def test_the_seedling_is_the_same() -> None:
    # Act
    mac = dict(re.findall(r"let (\w+) = Color\(hex: 0x(\w+)\)", source(MAC, "Theme.swift")))
    phone = dict(re.findall(r"val (\w+) = Color\(0xFF(\w+)\)", source(PHONE, "Theme.kt")))

    # Assert
    assert len(phone) == 8
    assert phone.items() <= mac.items()


def test_charts_are_drawn_in_the_same_colours_in_the_same_order() -> None:
    # Act
    series = part(source(MAC, "BoardBlocks.swift"), "enum ChartInk", "]\n}")
    mac = re.findall(r"light: (0x\w+), dark: (0x\w+)", series)
    charts = source(PHONE, "BoardCharts.kt")
    phone = [
        re.findall(r"0x\w+", part(charts, f"val {name} = listOf(", ")"))
        for name in ("LIGHT", "DARK")
    ]

    # Assert
    assert len(mac) == 6
    assert list(zip(*phone, strict=True)) == mac


def test_text_has_the_same_sizes_and_weights() -> None:
    # Arrange
    def read(text: str) -> dict[str, tuple[str, str, bool]]:
        found = re.findall(
            r"(?:static var|val) (\w+): \w+ .*?sized\((\d+)([^)\n]*)\)?",
            part(text, "Typeface {"),
        )
        return {
            name: (
                size,
                next((w for w in ("medium", "semibold") if w in more.lower()), "regular"),
                "rounded" in more,
            )
            for name, size, more in found
        }

    # Act
    mac, phone = read(source(MAC, "Theme.swift")), read(source(PHONE, "Theme.kt"))

    # Assert
    assert len(mac) >= 9
    assert phone == mac


def test_shapes_have_the_same_measures() -> None:
    # Act
    mac = dict(
        re.findall(r"let (\w+): CGFloat = (\d+)", part(source(MAC, "Theme.swift"), "enum Metrics"))
    )
    phone = dict(
        re.findall(r"val (\w+) = (\d+)\.dp", part(source(PHONE, "Theme.kt"), "object Metrics"))
    )

    # Assert
    assert len(mac) >= 7
    assert {name: phone.get(name) for name in mac} == mac


@pytest.mark.parametrize(("folder", "place"), [("values", 0), ("values-night", 1)])
def test_what_android_draws_itself_has_groots_colours(folder: str, place: int) -> None:
    # Arrange
    palette = colours(source(PHONE, "Theme.kt"))
    kept = dict(
        re.findall(r'<color name="(\w+)">#(\w+)<', source(RESOURCES / folder, "colors.xml"))
    )

    # Act
    expected = {name: palette[name] for name in kept}

    # Assert
    assert kept
    for name, value in kept.items():
        colour, alpha = int(value[-6:], 16), int(value[:-6] or "FF", 16) / 255
        assert colour == expected[name][place]
        assert alpha == pytest.approx(expected[name][2], abs=0.003)


@pytest.mark.parametrize(
    ("swift", "cases", "kotlin", "names"),
    [
        ("BoardModel.swift", "enum BoardSection", "BoardModel.kt", "enum class BoardSection"),
        ("BoardActivity.swift", "enum ActivityKind", "BoardActivity.kt", "enum class ActivityKind"),
    ],
)
def test_the_board_has_the_same_places(swift: str, cases: str, kotlin: str, names: str) -> None:
    # Act
    mac = titles(part(part(source(MAC, swift), cases), "case ", "\n"))
    phone = re.findall(r'[A-Z]+\("(\w+)"', part(source(PHONE, kotlin), names))

    # Assert
    assert len(mac) >= 4
    assert phone == mac


def test_settings_have_the_same_pages_in_the_same_order() -> None:
    # Arrange
    names = {
        name: re.findall(r'static let (?:title|page) = "([^"]+)"', source(MAC, file))[0]
        for name, file in {
            "ApprovalsPane.title": "Approvals.swift",
            "ChatApp.page": "Settings.swift",
            "DevicesPane.title": "Devices.swift",
            "MCPPane.title": "MCPSettings.swift",
            "PrivacyPane.title": "Privacy.swift",
        }.items()
    }
    preferences = source(MAC, "Settings.swift")
    names |= {"toolWriting": re.findall(r'toolWriting = "([^"]+)"', preferences)[0]}
    model = source(PHONE, "SettingsModel.kt")
    constants = dict(re.findall(r'const val (\w+) = "([^"]+)"', model))

    # Act
    # The last one there is for a page nobody drew: it has a plain symbol.
    listed = re.findall(r'Section\(title: ([^,]+), symbol: "(?!circle\.grid)', preferences)
    mac = [names.get(title.split(".")[-1], names.get(title, title.strip('"'))) for title in listed]
    phone = [
        constants.get(title, title.strip('"'))
        for title in re.findall(r"^ +Section\(([^,]+), Icons", model, re.MULTILINE)
    ]

    # Assert
    assert len(phone) >= 12
    assert phone == [page for page in mac if page not in MAC_ONLY_PAGES]


def test_settings_have_the_same_names() -> None:
    # Arrange
    mac, phone = source(MAC, "Settings.swift"), source(PHONE, "SettingsModel.kt")

    # Act & Assert
    titles_there = pairs(part(mac, "static let titles = [", "\n    ]"))
    assert len(titles_there) > 10
    assert pairs(part(phone, "val TITLES = mapOf(", "\n        )")) == titles_there
    spelled = pairs(part(mac, "static let spelled = [", "\n    ]"))
    assert pairs(part(phone, "val SPELLED = mapOf(", "\n        )")) == spelled


@pytest.mark.parametrize(
    ("folder", "name"), [(MAC, "BoardModel.swift"), (PHONE, "Blocks.kt")], ids=["mac", "phone"]
)
def test_whatever_groot_can_draw_is_drawn(folder: Path, name: str) -> None:
    # Arrange
    kinds = {kind.model_fields["kind"].default for kind in get_args(Block)}
    text = source(folder, name)

    # Act
    known = {kind for kind in kinds if re.search(rf'"{kind}"(:| ->)', text)}

    # Assert
    assert len(kinds) >= 11
    assert known == kinds


@pytest.mark.parametrize(
    ("folder", "name"), [(MAC, "Settings.swift"), (PHONE, "Settings.kt")], ids=["mac", "phone"]
)
def test_every_kind_of_setting_has_its_control(folder: Path, name: str) -> None:
    # Arrange: what is typed is the rest.
    typed = {"text", "path"}

    # Act
    text = source(folder, name)
    drawn = {kind for kind in get_args(Kind) if f'"{kind}"' in text}

    # Assert
    assert drawn == set(get_args(Kind)) - typed


@pytest.mark.parametrize(
    ("folder", "name"), [(MAC, "Groot.swift"), (PHONE, "Proposal.kt")], ids=["mac", "phone"]
)
def test_what_a_yes_means_is_said_in_the_same_words(folder: Path, name: str) -> None:
    # Act
    text = source(folder, name)
    said = {level: words in text for level, words in _CONSEQUENCES.items()}

    # Assert
    assert all(said.values()), said


@pytest.mark.parametrize(
    "words",
    [
        "Ask Groot",
        "Ask a follow-up",
        "Review before it runs",
        "Later",
        "Reject",
        "Undo",
        "New Conversation",
        "Speak Responses",
        "Open When Groot Draws",
        "Clear What You Don't Keep",
        "Kept until you take it off",
        "Open this address in your browser?",
        "Add a Device",
        "Scan…",
        "scan this in Settings → Devices, or paste the code there",
        "Hold its code to the camera, close enough to fill the picture.",
        "The code, for a camera",
        "Groot may not use the camera.",
        "Match System",
        "In the morning briefing",
        "Waiting for you",
        "Write a skill",
        "How it is now",
        "When Groot should use it",
        "Groot worked this out, maybe from what others wrote.",
        "Always Allow…",
        "Run and Always Allow",
        "You can take it back in Settings → Approvals.",
        "Nothing yet. Choose Always Allow… on something that waits for your yes, or add it here.",
        "You asked for it",
        "Always allowed",
        "Add a file or picture",
        "Do it now",
        "Pause it",
        "Resume it",
    ],
)
def test_the_same_things_are_called_the_same(words: str) -> None:
    # Act
    places = {
        "mac": any(words in file.read_text() for file in MAC.glob("*.swift")),
        "phone": any(words in file.read_text() for file in PHONE.glob("*.kt")),
    }

    # Assert
    assert places == {"mac": True, "phone": True}


def test_as_many_files_go_with_a_question_as_the_service_takes() -> None:
    # Act
    mac = re.findall(r"static let (?:most|largest) = ([\d_]+)", source(MAC, "Attachments.swift"))
    phone = re.findall(r"const val (?:MOST|LARGEST) = ([\d_]+)", source(PHONE, "Attachments.kt"))

    # Assert
    assert [int(number) for number in mac] == [MAX_FILES, FILE_BYTES]
    assert [int(number) for number in phone] == [MAX_FILES, FILE_BYTES]


def test_what_is_kept_leads_to_the_same_place() -> None:
    # Act
    mac = part(source(MAC, "Privacy.swift"), "places: [String: BoardPlace] = [", "\n    ]")
    phone = part(source(PHONE, "Privacy.kt"), "PLACES = mapOf(", "\n)")

    # Assert
    there = dict(re.findall(r'"(\w+)": \.(\w+)', mac))
    assert len(there) >= 6
    assert {
        name: place.replace("_", "").lower()
        for name, place in re.findall(r'"(\w+)" to BoardPlace\.(\w+)', phone)
    } == {name: place.lower() for name, place in there.items()}


def test_a_camera_looks_for_the_codes_groot_makes() -> None:
    # Act
    mac = re.search(r'static let prefix = "([^"]+)"', source(MAC, "Scan.swift"))
    phone = re.search(r'const val PREFIX = "([^"]+)"', source(PHONE, "Scan.kt"))

    # Assert
    assert mac and phone
    assert mac[1] == phone[1] == CODE_PREFIX


def test_every_file_the_guide_names_is_there() -> None:
    # Act
    named = set(re.findall(r"`([\w/]+\.(?:swift|kt))`", GUIDE.read_text()))
    there = {file.name for folder in (MAC, PHONE) for file in folder.glob("*.*")}

    # Assert
    assert len(named) > 20
    assert named - there == set()


def test_every_screen_of_the_phone_is_in_the_guide() -> None:
    # Arrange
    guide = GUIDE.read_text()

    # Act
    screens = {file.name for file in PHONE.glob("*.kt") if "@Composable" in file.read_text()}

    # Assert
    assert {name for name in screens if f"`{name}`" not in guide} == set()
