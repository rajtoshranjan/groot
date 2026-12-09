# Phase 3: voice

Hold a key, ask out loud, let go, hear the answer. No typing, no clicking,
nothing paid, nothing downloaded beyond what macOS already has.

```
hold ⌥ /  →  "tink"  →  "am I free Thursday 3 to 5?"  →  let go: "pop"  →  Groot answers aloud
```

- **Hearing you:** Apple's speech recognizer (the Speech framework on macOS 26), on your Mac. Your voice never leaves the machine; only the recognized text goes to Groot, exactly like a typed question. It takes well under a second and a few MB of memory.
- **Answering:** macOS's built-in `say`.
- **When it listens:** only while you hold the keys. A tap shorter than 0.3 s is ignored. Holding again while it is still speaking stops the old answer.

## Set it up

The helper is a menu bar app built from `clients/macos/Sources/`. It needs
macOS 26 and the command line tools for `swiftc`:

```sh
xcode-select --install          # once, if `swiftc` is missing
clients/macos/make-cert.sh      # once: the "Groot Local" signing certificate
clients/macos/build.sh          # builds clients/macos/build/Groot.app
open clients/macos/build/Groot.app
```

The first time you hold ⌥/, macOS asks whether Groot may use the
microphone: allow it. For screen questions (⌥⇧/) and fills, grant
Accessibility and Screen Recording from the helper's menu. Builds signed with
the "Groot Local" certificate keep these permissions; without it each rebuild
is a new ad-hoc signed app and macOS asks again. Turn on **Open at Login** in its menu to start it with
your Mac.

The helper starts the Groot service and, when Groot reaches Claude through
OCP, OCP too, unless they are already running. It restarts either one if it
stops (giving up after three quick failures, shown in its menu), and stops
what it started when you choose **Quit Groot**. Their output goes to
`.groot/logs/serve.log` and `.ocp/ocp.log`. With **Open at Login** on, logging
in to your Mac starts all of it. The helper only runs this repo's
`.venv/bin/groot` and `deploy/ocp/start.sh`; it holds no logic of its own.

Apps opened at login get a bare `PATH`, so `build.sh` records where `node` and
`claude` are. Rebuild after they move (a new nvm Node version, for example).

If another app already owns ⌥/, the helper uses ⌃⌥/; its menu shows
which. ⌥⇧Space opens a box for a typed question.

Check recognition without the microphone:

```sh
say -o clients/macos/build/q.aiff "Am I free on Thursday between three and five?"
clients/macos/build/Groot.app/Contents/MacOS/Groot --transcribe clients/macos/build/q.aiff en-IN
```

## Hindi and voices

Set the language you speak with `GROOT_VOICE_LOCALE` (default `en-IN`; `hi-IN`
for Hindi), then quit and reopen the helper. English (India) uses Apple's
newest recognizer. Hindi uses the dictation recognizer, whose model macOS
installs only for languages you enable: add Hindi under System Settings →
Keyboard → Dictation → Languages first.

Answers are spoken in the system voice. For a different one, list them with
`say -v '?'` and set `GROOT_VOICE_TTS_VOICE`, for example `Rishi` (English,
India) or `Lekha` (Hindi). Download more in System Settings → Accessibility →
Spoken Content → System Voice → Manage Voices.

## The done test

Ask your 10 test questions out loud: each should get the same answer as typed.
Then use it for a week. `groot stats` has a voice column; done is when it isn't
zero because you chose it.
