# Phase 3: voice input

No custom speech-to-text: an existing dictation app types into the same
hotkey, and Groot logs it as voice so you can see whether you choose it.

## Set it up

1. Add the **Ask Groot (voice)** Raycast script (`clients/raycast/ask-groot-voice.sh`) and give it its own hotkey.
2. Pick a dictation app:
   - **macOS Dictation** (Settings → Keyboard → Dictation). Press the dictation key in the Raycast field and speak. It supports Hindi and English (India), and on-device recognition when available.
   - Any app that types where the cursor is (Superwhisper, MacWhisper, Wispr Flow) works the same way.
3. If you mix Hindi and English, try your 10 test questions in each app and keep the one that gets dates and names right. Parakeet-based apps cover only English and European languages.

## The done test

- Speak your 10 test questions. Each should get the same answer as typed.
- Use it for a week. `groot stats` has a voice column: done is when it isn't zero because you chose it.
