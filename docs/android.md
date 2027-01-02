# Groot on Android

The app is a whole Groot, not a remote control for one. The same service that runs on your Mac runs
inside it, on its own copy of what Groot knows, and it looks and reads like the Mac app
([one product on every device](design.md)). It needs Android 13 or newer.

It works by itself, with a model of its own under **Settings → Model**. Better, make it one of
[your devices](devices.md): then it knows what your Mac knows, and goes on with the same
conversation.

## What it does

| | |
| --- | --- |
| **Ask** | Type at the foot of the board, or press the microphone. Add files and pictures with the paperclip ([which](attachments.md)). The answer comes back in the same panel; ask something else meanwhile, or stop it. |
| **Say yes** | A write that waits for you is shown in full, with **Run**, **Reject**, **Later** and [**Always Allow…**](approvals.md#what-you-always-allow), wherever it was asked for. |
| **The board** | The cards Groot draws, and beside them Today, Notebook, Tools and Activity, with all that you can do there on the Mac. |
| **Settings** | The same pages, sign-ins with Google and ChatGPT included. What only a computer does isn't listed. |
| **Reminders** | They ring as notifications at their time, also when the app is closed: Android's own alarm wakes it. |
| **Scheduled tasks** | Listed in Today: do one now, pause or cancel it. A computer does them at their time ([why](scheduled-tasks.md#what-it-needs)). |
| **From anywhere** | Choose Groot as the phone's digital assistant (**Settings → Voice → Choose the Assistant**), share a text, files or pictures to it, add its tile to the quick settings, or its widget to the home screen. |
| **Away from the app** | A question you asked goes on, and its answer comes as a notification. **Stay connected**, in Settings → Devices, keeps Groot running for changes and notifications from your other devices. It uses more battery and Android shows a notification for it. |

Your voice is recognized on the phone itself where Android can do that. For a language the phone
hasn't got, its usual speech service is used, which may send what it hears to its maker.

## When you open Groot

You can type or speak while Groot starts. A question waits in memory until the service is ready.
Stop it or replace it before then and it won't be sent. You can read saved cards while the
service starts. The card controls appear when the Board connects, and live cards get fresh data.

With **Settings → Devices → Stay connected** on, returning to Groot can skip a cold start.
Android shows a persistent notification and the phone uses more battery. Android may still stop
the process.

## Join your other devices

On the Mac choose **Settings → Devices → Add a Device**. In the app choose **Settings → Devices →
Scan…**, hold the phone to the code on the Mac's screen, and say yes on the Mac. The other way round
works too: **Add a Device** on the phone, **Scan…** on the Mac. Without a camera, copy the code and paste it.

## What it doesn't do

- **Look at the screen or use other apps.** Groot never taps, types or reads outside its own app.
- **Run tools it made, code, Claude Code, Codex or MCP servers that are a command.** A phone has no
  sandbox and starts no programs. With your computers as other devices, Groot asks them.
- **Lead.** A phone sleeps too often to look after timers and shared sign-ins, so a computer does. Only one
  that was on its own looks after them until a computer that joined takes over, about two minutes
  later. When a reminder or a timed to-do is due and no computer is there, the phone rings.
- **The wake phrase and [Voice ID](voice-id.md).**

## When your computers are off

The phone goes on by itself, if it can reach a model. With ChatGPT as your model, sign in on the phone too, once, under
**Settings → Model**: the sign-in that came from your computer lasts an hour without it. Or add a model with a key under
**Backup models** there, and the phone turns to that one by itself. The same goes for MCP
servers that sign in through the browser. [What waits for a computer](devices.md#when-only-the-phone-is-on) is listed there.

A sign-in made on the phone stays on it. When you lose the phone, end that one at OpenAI, or where the server is from:
**It's Lost** on another device ends only the ones they share.

## Build it

You need `uv`, Python 3.11 beside the project's 3.13, Rust with the `aarch64-linux-android` and
`armv7-linux-androideabi` targets, JDK 17, and the Android SDK (platform 36) with NDK 27.1. Set
`ANDROID_HOME`, and `ANDROID_NDK_HOME` if the NDK is somewhere else. Then, from the repository root:

```sh
uv sync --frozen
uv run --frozen clients/android/prepare.py arm64
clients/android/gradlew -p clients/android assembleArm64Debug
```

`adb install -r clients/android/build/outputs/apk/arm64/debug/Groot-arm64-debug.apk` puts it on a
phone. For an older phone with 32-bit Android, say `armv7` and `assembleArmv7Debug`. What
`prepare.py` downloads is checked against `uv.lock` or a fixed hash, and stays in `.tools/android/`.

There are two builds because Python for Android ended its 32-bit support at 3.11. So **the code in
`src/groot` has to run on Python 3.11 too**.

### Test startup on your phone

The benchmark build runs with R8, resource shrinking and a Baseline Profile. It uses the local
debug key so you can upgrade a debug build signed with that key and keep your data. Release
builds are signed [on GitHub](#release-it). For the 32-bit Galaxy A13, after preparing `armv7`, run

```sh
clients/android/gradlew -p clients/android assembleArmv7Benchmark
adb install -r clients/android/build/outputs/apk/armv7/benchmark/Groot-armv7-benchmark.apk
adb shell am start -S -W -n dev.groot.android/.MainActivity
adb logcat -d -s Groot:I ActivityTaskManager:I | grep -E 'Groot|dev.groot.android'
```

For 64-bit Android use `arm64` and `assembleArm64Benchmark`. The launch command stops any
current work in the app. Measure several times with the phone unlocked. Android's first frame,
the saved Board preview and the fully drawn live Board are separate milestones. An answer may
also wait for the selected model library or the network.

### Python dependencies

The app gets the Python libraries `uv sync` installed, without their compiled parts. Most work
without them. Those that don't are in `COMPILED` in `prepare.py`, which builds them for the phone. A new
dependency that needs its compiled part goes there too, or it fails on a phone only.

## Release it

`.github/workflows/android-release.yml` builds the app, signs it and gives it to your testers through
Firebase App Distribution. Push a tag; what follows `android-v` is the version testers see:

```sh
git tag android-v0.2 && git push origin android-v0.2
```

Or choose **Actions → Android release → Run workflow**, where you can write what is new.

Each release has two builds, and testers see both in the same list. `0.2` is for most phones.
`0.2-32bit` is only for older ones with 32-bit Android, where the other one doesn't install. The notes
say so too. If one build fails, the other is still sent: choose **Re-run failed jobs** for the rest.

Set it up once:

1. **Firebase.** The app there has to have the package name `dev.groot.android`. Open **App
   Distribution**, press **Get started**, and make a group of testers with yourself in it.
2. **A service account.** In the project's Google Cloud console, under **IAM & Admin → Service
   Accounts**, make one with only the role **Firebase App Distribution Admin**, and download a JSON
   key for it.
3. **A signing key.** Keep the file and its password somewhere safe, outside the repository. An update
   installs over the app only when it has the same key. Without it, testers have to remove Groot
   first, and what it keeps on the phone goes with it.

   ```sh
   keytool -genkeypair -keystore groot-release.p12 -storetype PKCS12 -alias groot \
     -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=Groot"
   ```

4. **GitHub.** Under **Settings → Secrets and variables → Actions**, add:

| | Name | Value |
| --- | --- | --- |
| Secret | `FIREBASE_SERVICE_ACCOUNT` | Everything in the JSON key file |
| Secret | `ANDROID_KEYSTORE_BASE64` | What `base64 -i groot-release.p12` prints |
| Secret | `ANDROID_KEYSTORE_PASSWORD` | The password you gave `keytool` |
| Variable | `FIREBASE_APP_ID` | The App ID in Firebase's project settings, `1:…:android:…` |
| Variable | `FIREBASE_TESTER_GROUPS` | The group's alias, or several with commas between |

A debug build has another key, so remove it from the phone before you install the first release.

## How it is built

```
 clients/android (Kotlin)                 src/groot (the same as everywhere)
 Panel · Board · Settings ──▶ Groot.kt ──▶ groot_android.py ──▶ cli.main([...]) ──HTTP──▶ service.py
                                                                                              │
 Phone.kt ◀── integrations/android.py ◀── notifications, sign-ins, iroh ◀─────────────────────┘
```

- The app has no logic of its own. A button runs the `groot` command the Mac's button runs, called
  in the same process instead of started (`groot_android.py`), and reads its JSON.
- `integrations/android.py` is the only code that calls into the app, and `Phone.kt` is all it can
  call: a notification, the browser, the phone's name and the network.
- The service's differences are in the shared code, behind `machine.on_android()`: Groot's own
  servers run in its process (`servers/in_process.py`), settings that do nothing on a phone are
  hidden (`settings_catalog.py`), and a phone leaves what must happen once to a computer.
- The preview uses the same Board store and markup parser as the whiteboard server. It opens
  `board.db` read-only after checking the registry. It never runs a tool or saves a second copy.
- Gradle generates `android-tools.json` from built-in servers with fixed descriptions, using empty
  temporary stores. Keep servers whose tools vary with settings out of `_FIXED`. The hub registers
  tools in the usual order, uses permissions from the active registry and opens those servers on
  first use. Missing or unreadable metadata falls back to normal discovery. The app copies
  bundled configuration on install and update.
- The alarms are the app's (`Alarms.kt`): one for the next reminder or timed to-do (`groot reminders next`), set anew whenever
  the lists change. When it rings, `groot reminders ring` decides whether this phone is the one to say it.
- `config/` is packed from the repository when the app is built. Never copy it, or anything else
  under `src/groot`, into `clients/android`.
- Everything stays in the app's private storage and is left out of Android's backups. The service
  hears only the phone itself and asks for its token, as on a computer.

## Check it

```sh
clients/android/gradlew -p clients/android testArm64DebugUnitTest
uv run pytest tests/test_android.py tests/test_android_catalog.py tests/test_design.py
uv run mypy --python-version 3.11 src/groot clients/android/src/main/python
```

The first tests the app's own logic, and the second the service as a phone runs it, and that the
app still looks like the Mac's. The third finds what Python 3.11 hasn't got. Before a change to what you can see, read [design.md](design.md).
