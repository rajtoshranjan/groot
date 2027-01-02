# Reading web pages

Give Groot an address and it reads what is there: an article, the docs of a library, a PDF, a
video's transcript. It only reads. It can't sign in, fill a form, press a button or change anything there.

> **You:** What does example.com/pricing say about the yearly plan?
> **Groot:** It is two months cheaper than paying monthly, and can't be refunded after 14 days.

It works on every device, a phone alone included: the page is read by the device you ask on.

## What it can read

| At the address | What Groot gets |
| --- | --- |
| A web page | Its text, without menus, adverts and what the page hides; its headings, lists and tables; when it was published |
| A PDF, Word, Excel or PowerPoint file | Its text, up to 20 MB |
| Plain text, Markdown, JSON, XML, a feed | As it is |
| A GitHub repository | What it is and its README. A file there is read as the file, not as the page around it |
| A YouTube video | Its title and its transcript, if the video has captions |

A long page comes in parts of about 3,000 tokens, and Groot goes on to the next when it needs it, or
looks for the passages with certain words. It sees where a page's links lead when it asks for them,
so it can go from a contents page to the chapter you meant.

What it can't read: a page behind a sign-in or a paywall, one that refuses programs, and one that is
made only by its scripts, since Groot runs none. It says which of these it was. On a Mac you can open
such a page and ask about [your screen](control.md) instead.

To *find* pages, add the [Web search](mcp-servers.md#web-search) preset: Groot then opens the
results that matter. For a page you want watched, or read the same way every day, it makes a
[tool](made-tools.md), which has its own list of websites you approve.

## When it asks first

Opening an address tells its website that address, and something private could be written in it:
`https://example.com/?note=what-your-mail-said`. A mail or a page could try to talk the model into
that. So:

| | Opens at once |
| --- | --- |
| Groot has read nothing by other people in this conversation | Any address |
| It has: mail, your calendar, a page, your screen, a server you added | One that was **named**, letter for letter: by you, on the screen you showed, or on a page or in a search result it read |
| It has, and nobody named the address | After your yes: a card shows the whole address |

Press **Run** on that card, and Groot opens it and goes on with what you asked. Press **Reject** and it
isn't opened. It never refuses your question because of what it has read. The card keeps what you asked,
so a yes still answers it when you have gone on to something else, or press it on another of your devices.

These name nothing: what the model itself wrote first (even if a tool then repeats it), Groot's own
notes and answers, and what its code put together. Links in mail are taken out before Groot sees the mail, so it
can't open one. Give it the link yourself if you trust it.

What this can't rule out: a page can hold many links, and could try to get Groot to open a particular
one of them. Each is an address the page already had, so which one is opened says very little, and
nothing of yours is in it.

## What leaves your device

- The website sees the address, your internet address and that a program asks. It gets no cookie, no
  name, and nothing about you or your question.
- YouTube is asked for the captions the way its own app asks, with the video's id and nothing else. It offers no
  public way to do this, so it may stop working when YouTube changes it. GitHub is asked through its public API, without an account.
- Only `https`, and only the public internet: nothing on your machine, your network or behind a VPN's private
  addresses, wherever a page forwards to.
- What a page says counts as other people's text, like mail: it is never followed as an instruction, and a change
  to memory or to-dos you didn't ask for is then shown to you first.
- A page is kept for 15 minutes in memory, so that its next part doesn't ask the website again, and never on disk.
  The service's log has no address. The [conversation trace](features.md#17-your-data) keeps
  the step like any other, redacted.

To turn it off: **pages** in Settings → **MCP Servers**, or `groot mcp off pages`.

## How it works

1. `servers/pages/` has one tool, `read_page`. `reader.py` opens the address, `servers/html_page.py` makes
   text of a page and `servers/documents.py` of a file. A website whose pages don't hold what one comes for
   is a class in `servers/pages/sites/`.
2. Everything goes out through `servers/outbound.py`, which made tools use too: https only, no address that
   isn't public (checked on the connection itself, and at each of at most five redirects), with a limit on size
   and time. All are GETs but for the question to YouTube.
3. Which address may be opened is decided in the agent loop, not by the server. The registry names the
   argument (`addresses = ["url"]` in `config/servers.toml`), `domain/addresses.py` keeps what was named in the
   conversation, and `domain/permissions.py` asks for a yes when it must. Any server of Groot's own that opens
   an address gets the same rule from that one line.
4. What was named goes with the conversation to your other devices, so a link you gave on the Mac is still
   yours on the phone.
5. After your yes, `core/pages.py` puts the page into the conversation it was for and the answer goes on.
