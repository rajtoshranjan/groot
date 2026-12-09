# Phase 3: voice

Press one hotkey, ask out loud, hear the answer. No typing, no dictation
settings, nothing paid.

```
⌥ Space  →  "tink"  →  "am I free Thursday 3 to 5?"  →  "pop"  →  Groot answers aloud
```

- **Hearing you:** [Whisper](https://github.com/openai/whisper) (large-v3-turbo), running on your Mac's Apple Silicon through MLX. Free and offline: after a one-time download, your voice never leaves the machine. Only the recognised text goes to Groot, like a typed question.
- **Answering:** macOS's built-in `say`.
- **When it stops listening:** after about a second of quiet once you've spoken (`GROOT_VOICE_SILENCE_SECONDS`), or at 15 seconds.

## Set it up

```sh
uv sync --extra voice          # the speech packages (about 1.1 GB, in .venv)
```

The first question downloads the speech model (about 1.6 GB) into
`.groot/models`; that one takes a few minutes. After that, recognition takes
about 4 seconds.

In Raycast, give **Talk to Groot** a hotkey. The first time, macOS asks whether
Raycast may use the microphone: allow it. You can also run it from a terminal:
`uv run groot talk`.

Groot (`uv run groot serve`) and, on your subscription, OCP
(`deploy/ocp/start.sh`) must be running.

## Hindi and voices

Whisper detects the language. If you mix Hindi and English and it guesses
wrong, set `GROOT_VOICE_LANGUAGE=en` or `hi`.

Answers are spoken in the system voice. For a different one, list them with
`say -v '?'` and set `GROOT_VOICE_TTS_VOICE`, for example `Rishi` (English,
India) or `Lekha` (Hindi). Download more in System Settings → Accessibility →
Spoken Content → System Voice → Manage Voices.

## The done test

Ask your 10 test questions out loud: each should get the same answer as typed.
Then use it for a week. `groot stats` has a voice column; done is when it isn't
zero because you chose it.
