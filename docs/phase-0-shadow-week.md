# Phase 0: shadow week

Seven days with the assistant you already have, before Groot answers anything
real. It decides go or no-go and produces the first rulebook. The code in this
repo can run on the fixture calendar meanwhile, but don't point it at real
data until this week is done.

## Setup (one evening)

- [ ] Create the dedicated assistant Google account, 2-step verification on.
- [ ] Share your real calendar to it, read-only ("See all event details").
- [ ] In your real Gmail, create forwarding filters that send only matching new mail to the assistant account. Never forward OTPs, password resets, bank, ID or medical mail.
- [ ] Connect the assistant account to the assistant you already use (Claude connectors, ChatGPT, Google's CC). Note any plan or country limits you hit.
- [ ] Copy the log template below into a private note.
- [ ] Write down your 10 test questions, one per line, in `~/.groot/questions.txt`. Phase 1 compares models on them and Phase 3 speaks them.

## Every day

Each time you ask the existing assistant something, or wish you could, add a row.

| Date | Question or wish | Answered well? (y/n) | What it missed | Rule you wished existed | Systems it needed |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

"Systems it needed" names anything beyond Gmail and Calendar, such as notes,
Slack or a bank. Those are the candidates for D3, systems no vendor joins up.

## End of week: decide

- [ ] Rank 5–10 jobs by how often they came up and how badly they were served.
- [ ] Write rulebook v1: the 10 rules the log asks for most. Mail rules go into `~/.groot/rulebook.toml` (`groot init` copies an example; `groot rules-check` validates it). Calendar rules are code, in `src/groot/servers/rules/rulebook/calendar.py`.
- [ ] Answer: does at least one job beat what the existing tools already do? If yes, go to Phase 1. If no, continue only as a declared learning project (see `scope.md`).
- [ ] Decide real-account mail access (default: stay on the dedicated account).
- [ ] Pick the motive track, utility or learning, before Phase 1 starts.
