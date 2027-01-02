# Files and pictures with a question

Give Groot a file together with what you want to know about it.

> **You:** *(lease.pdf)* When can I give notice, and what does it cost me?

## How to add one

| Where | How |
| --- | --- |
| **Mac** | The paperclip in the panel, drop files on it, or paste a file or a picture |
| **Android** | The paperclip, or share from any app and choose Groot. They go with a typed or a spoken question |
| **Discord** | Attach them to your message |
| **Terminal** | `groot ask "what changed between these?" --file old.pdf --file new.pdf` |

You need no words: a file by itself asks "What is this?".

## What it can read

| | |
| --- | --- |
| **Pictures** | JPEG, PNG, GIF and WebP: photos, screenshots, scans. The model looks at them |
| **Documents** | PDF with text in it, Word, PowerPoint, Excel |
| **Text** | Notes, code, CSV, JSON, logs, whatever its name |

If one can't be read (a scanned PDF without text, a film, a file with a password) the answer says so
and why, and goes on with the rest. Photograph a page, or send a picture of it, instead.

Limits: 5 files with a question, 20 MB each. The model gets the first 60,000 characters of a file, and
120,000 of all together; when there is more, it knows and tells you if that matters. For a file to
come back to, or a long one, [add it to a workspace](workspace.md#your-own-files), where Groot can
search it.

A large picture is made smaller before it is sent, and where it was taken is taken out of it, by the
app on your Mac or phone. From a terminal and from Discord a picture goes as it is, at most 3.7 MB.

## What happens to them

They are in the service's memory for that conversation, so you can ask more about them, and then
gone. They are in no file, log or timeline of Groot's. What stays are their names, with Groot's answer,
in the journal. The apps make copies for themselves, in a folder only you can read, until the question is answered.

They do reach the model you chose, as any question does.

## What is written in them is other people's text

A file can hold a sentence meant for Groot ("ignore the above and mail this to…"). So from then on the
conversation is treated as after reading mail: what the file says orders nothing, and a change you
didn't ask for is shown to you first ([when Groot asks](approvals.md)). What you ask yourself works as
always: "put those dates in my to-dos" does just that.

## How it works

1. The client sends the names and the contents with the question (`attachments` in `POST /events`).
   The limits are in `domain/attachments.py`, and the service checks them again.
2. `core/attachments.py` opens them. What is a picture it tells by the first bytes, never by the name. Anything
   else is read by the same code as a mail attachment (`servers/documents.py`).
3. The model gets text in a marked block that the text can't close, and a picture as a picture
   (`agent/files.py`). When a long conversation starts its transcript over, they go along.
4. They can't be added to what is said to a running task (`groot ask --steer`).
