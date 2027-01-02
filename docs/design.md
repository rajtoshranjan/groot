# One product on every device

Groot on a Mac and Groot on a phone are one thing in two sizes. Somebody who knows one finds
everything in the other: the same seedling, the same places, the same words, the same colours.
This page says what is the same everywhere, what a device may do its own way, and what to do when
you change something you can see.

**A change to one app is not done until the other has it**, or until the list of differences below
says why it doesn't. `tests/test_design.py` reads both apps' sources and fails when they have come
apart.

## What makes it Groot

- **One panel.** What you ask, what Groot answers and what waits for your yes appear in the same
  sheet, one thing at a time. No chat history, no second window, no toast beside it.
- **One board.** What Groot draws, and beside it Today, Notebook, Tools and Activity. The board is
  for what you look at, Settings for what you set, and nothing is in both.
- **One character.** The seedling shows what Groot is doing wherever it appears: it listens, thinks,
  speaks, shrugs when stopped and wilts when something went wrong. No spinner stands in for it in
  the panel.
- **One accent**, the seedling's green, and at most one filled button in view: the next thing to do.
- **Yellow only ever means “waiting for you”**, red only that something failed or can't be brought
  back.
- **Rounded type is Groot's own voice** (the field, titles, buttons). What is read at length is in
  the system's plain face, and times, addresses and scripts are monospaced.
- **Said once, in plain words.** A line says what happens, not which part of Groot does it. An error
  says what to do next, and gives back what was typed.
- **Nothing to be afraid of.** What can be undone says Undo for a few seconds. What can't is asked
  first, in full, with the button named after what it does: “Delete”, never “OK”.

## The same everywhere

| What | On the Mac | On the phone |
| --- | --- | --- |
| Colours, type, measures, buttons, fields | `Theme.swift` | `Theme.kt`, `Components.kt`, `Icons.kt` |
| The seedling | `Seedling.swift` | `Seedling.kt` |
| The panel: asking, answers, reviewing | `Panel.swift`, `PanelViews.swift` | `Panel.kt`, `PanelModel.kt` |
| A write that waits for a yes, times in words | `Groot.swift` | `Proposal.kt`, `Moments.kt` |
| What is always allowed: on a card, and its page in Settings | `Approvals.swift` | `Approvals.kt` |
| Files and pictures with a question | `Attachments.swift` | `Attachments.kt` |
| The board and its tabs | `Board.swift`, `BoardView.swift`, `BoardModel.swift` | `Board.kt`, `BoardModel.kt`, `Blocks.kt` |
| What a card can hold | `BoardBlocks.swift` | `BoardBlocks.kt`, `BoardCharts.kt`, `BoardDrawings.kt`, `Inline.kt` |
| Lists, pages and notices on the board | `BoardLibrary.swift` | `BoardLibrary.kt` |
| Today | `BoardToday.swift`, `Todos.swift`, `Reminders.swift`, `Scheduled.swift`, `Tasks.swift` | `BoardToday.kt`, `Scheduled.kt` |
| Notebook, and what Groot knows about you | `BoardNotebook.swift`, `Workspace.swift`, `Memory.swift` | `BoardNotebook.kt` |
| Tools Groot made | `MadeTools.swift` | `MadeTools.kt` |
| Skills, on the same page | `Skills.swift` | `Skills.kt` |
| Activity | `BoardActivity.swift`, `Tokens.swift` | `BoardActivity.kt` |
| Settings: pages, names, search | `Settings.swift` | `Settings.kt`, `SettingsModel.kt` |
| Devices | `Devices.swift` | `Devices.kt` |
| A device's code as a picture, and the camera that reads it | `Scan.swift` | `Scan.kt` |
| MCP servers | `MCPSettings.swift` | `Servers.kt` |
| Privacy | `Privacy.swift` | `Privacy.kt` |
| The menu | `App.swift` | `MainActivity.kt` |

Values and names are the same letter for letter: a colour called `waiting` is called that in both,
with the same two values. The Mac's `Theme.swift` leads. The service's own words (help for a
setting, why something failed, what came of a change) come from the service and are never written
again in an app.

**Discord and the terminal** have no look of their own, only the words: what a yes means is said as
in the panel (`core/chat.py`), and what a change gave back is told by `told` in
`domain/board/data.py` for all of them.

## What a phone does its own way

Each of these has a reason. Anything else that differs is a mistake.

| On the phone | Why |
| --- | --- |
| The panel is at the foot of the screen and stays there; on the Mac it is called with a key | The thumb is there, and a phone has no hotkey |
| Text is one step larger, and nothing to touch is smaller than a finger | It is read in the hand and has no pointer |
| Tabs show a symbol, and only the open one its name, as on a narrow board on the Mac | The width of a phone |
| Settings open as a list of pages, not as a sidebar beside one | The same |
| A control sits under its text when both don't fit on a line, and long names of a bar chart stand above their bars | The same |
| What can be done with a scheduled task is written out under it; on the Mac it is symbols with their names on hover | A finger can't hover |
| `ground`, `text` and `secondary` are colours of its own | The Mac's windows are glass over the desktop and take the system's colours for text |
| The rounded face is Nunito | Apple's isn't free to ship |
| An answer that comes while the app is away is a notification | There is nothing else to see it on |
| Ask from anywhere: the assistant gesture, sharing text, files and pictures into Groot, a tile and a widget | What a phone has in place of hotkeys |
| Files are chosen or shared, not dropped or pasted, and go with a spoken question too | A phone has no other window to drag from; on the Mac a question is spoken without the panel |
| On a cold start the question field opens first and saved cards appear read-only until the service answers | The phone starts the service inside the app. On the Mac it usually runs already. |
| **Stay connected**, in Settings → Devices | Android puts an app to sleep |
| The picture of a device's code fills the card | A computer's camera has to read it off a small screen |
| No **Made by Groot** page, and no settings about what only a computer does | A phone has no sandbox, agents or voice engines: `COMPUTER_ONLY` in `settings_catalog.py` hides them |
| Nothing about Voice ID, the screen, or doing things in other apps, so no **Yes to all like this** | The phone app doesn't do these |
| No **Where** in Privacy | An app's own folder can't be opened on a phone |

## When you change something you can see

1. Change it in both apps, in the files of the same row above.
2. A new colour, measure, page, tab, kind of block or name for a setting: `tests/test_design.py`
   compares them already. Something else that has to stay the same: add it there.
3. Look at it in the light and in the dark, with the largest text, and on a phone 360 points wide.
4. Something only one of them can do: add a line, and why, to the table of differences.
5. A new screen: add it to the table of files. The test asks for that too.

Words are part of the look. Search for the sentence in the other app before you write a new one.
