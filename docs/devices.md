# Your devices

Groot can run on more than one of your machines. Any mix works: a Mac and a Raspberry Pi, two
Macs, a Linux box and a laptop, an [Android phone](android.md). It is the same Groot on each: it knows the same things, goes on with
the same conversation and is set up once. No device is special, and you need no account and no VPN.

Each device thinks for itself, on its own full copy of everything. So Groot is as fast on each as on
one alone, and works on when the others are off. A phone needs [a sign-in of its own](#when-only-the-phone-is-on) for that.

## Add a device

1. Install Groot on the new machine ([Mac](voice.md#set-it-up), [Linux](linux.md), [Android](android.md)).
2. On a device you already have, choose **Settings → Devices → Add a Device**, or run:

   ```
   groot devices add
   ```

   It shows a code, which works once and for 10 minutes, in the apps as a picture too. Whoever has
   it can ask to join, so show or send it only to yourself.
3. On the new machine, choose **Settings → Devices → Scan…** and hold the picture to its camera, or
   paste the code there. In a terminal, run `groot devices join` and paste it. Changed your mind while it waits for the yes? **Cancel**, or `groot devices stop-joining`.
4. The first device asks: *Let Office Mac (macOS 26.5) in?* Say yes.

It works both ways: a phone reads a Mac's screen, and a Mac's camera reads a phone's. A Mac sees less
sharply, so hold the phone about a hand's length from it. The camera is on only until the code is read
or you close the sheet, and no picture is kept or sent.

The new device then fetches everything, and you can use it: there is nothing to sign in to and nothing to set up.

If Groot already knows things on the new machine, it asks what to do with them: **Bring Them Along** adds them to
what your others have, and **Use What the Others Have** leaves them out. In a terminal: `groot devices join --add` or `--replace`.

Joining works whole or not at all. Both devices must have a Groot that can be together, which is checked before you are asked
for a yes. What the others have is fetched first, and only then does what was here make way. If the connection breaks off
before that, everything is as it was. And a device whose others have nothing yet keeps what it has, whatever you chose.

**A copy is kept.** Before a device shares anything, the new one and the one it joins alike, a copy of what it has goes to `backups/`
in its data folder. It stays there for `GROOT_RETENTION_DAYS`. **Settings → Privacy → Bring Back…**, or `groot privacy bring-back`, adds
what is in it and no longer on your devices, and changes nothing else. Sign-ins and settings aren't brought back.

```
$ groot devices
Living-room-Pi  (Debian GNU/Linux 13 (trixie))  there now, master
MacBook  (macOS 26.6)  this device  Claude Code
Office-Mac  (macOS 26.5)  last seen Mon 28 Dec, 14:10  Codex
```

A device is called what it is called on your network. `GROOT_DEVICE_NAME` gives it another name.
Add the third device from either of the first two: they tell each other about it.

## What is the same everywhere

| On every device | Only on its own |
| --- | --- |
| Memory, reminders, to-dos, tasks, the notebook and its files, the whiteboard | The device's own key, and the token its apps use |
| Tools Groot made, MCP servers you added, mail rules | Voice engines, models, microphone and speaker |
| Past conversations, the timeline, activity, usage | Logs, eval labels and bakeoff reports |
| Settings, model keys and sign-ins | Settings about one machine, and how the Mac app looks |
| How your voice sounds ([Voice ID](voice.md#voice-id)) | Whether Voice ID is on, and the model it needs |

A change is on the others within a second or two. One that was off catches up as soon as it meets any of the others.

**Changed on two devices at once.** Changes to different things are both kept, and so are changes to different parts of
one thing: its text here, its date there. When both changed the same part, **the later change stays**. The earlier
one isn't lost: see it on the board under **Activity → Replaced**, or with `groot devices replaced`, and put it back there or with
`groot devices put-back <id>`. It is kept for `GROOT_RETENTION_DAYS`. A deletion wins over an edit.
In the notebook every draft from either device stays in the entry's history. When two devices replaced the same file, the
earlier one stays beside it as *… (other version)*.

**Deleting past conversations or the timeline** deletes them on every device. **Settings → Privacy** names those that haven't
heard of it yet. What grows old goes on each device by that device's own settings: one that keeps past conversations for a week
deletes none from another that keeps them for a year.

**A lost file is no deletion.** When `profile.md`, `rulebook.toml`, `servers.toml` or `settings.env` is gone from one device's data folder,
Groot writes it again from what your devices share. To let go of what is in one, take it out of the file, or use Settings.

**Memories about one device.** Say "the Living-room-Pi has the big speaker", and Groot thinks of it when you are on
that device. On the others it can still look it up.

## Set up once

Settings, model keys and sign-ins are the same on all your devices. Change one anywhere and the
others take it up by themselves; Groot starts again there for a second or two, once it has nothing to do.

- **Settings** move from `.env` to `settings.env` in the data folder once you have a second device. What is about one
  machine stays in its `.env`: its name, ports, folders, voice engines and banners. The names in `.env` that aren't Groot's
  never leave the machine.
- **Something different on one device.** Right-click a setting and choose **Only on This Device**, or use
  `groot settings set --here <name> <value>`. It is then marked *Only on this device*. **Same as on Your Other Devices** undoes it.
- **Model keys.** Put them under **Settings → Model** (`GROOT_ANTHROPIC_API_KEY`, `GROOT_OPENAI_API_KEY`) and every device has
  them. A key in one machine's environment wins there. A model that runs on one machine, such as
  [OCP](ocp.md), stays there: give the others another provider, only on them.
- **Sign-ins** to ChatGPT, Google and MCP servers reach every device. Sign in again on any computer, and all are signed in.
  Claude Code and Codex have sign-ins of their own, which Groot never touches: sign in to them on each machine.

## The master

Some things must happen once: ringing a reminder, the morning briefing, [scheduled tasks](scheduled-tasks.md), the timers of made tools, answering
on Discord, renewing a sign-in. One of your devices does them, and is the **master** for the time being. It
is no different from the others, and it isn't needed for a question, a change or a job elsewhere.

When it goes to sleep or goes down, the next one takes over within a minute, and a reminder that was due meanwhile
comes then. When the first is back for two minutes, it takes the role again.

Choose who comes first by dragging them in **Settings → Devices**, or with `groot devices order "Living-room-Pi" "MacBook"`.
Until you do, those without a battery come first. `GROOT_CAN_BE_MASTER=false` on a device keeps it from ever being
master. If none of your devices is always on, reminders wait while all of them sleep.

### When only the phone is on

Ask it anything: it answers on its own, with all that Groot knows. Two kinds of sign-in need a thought, though. Those to ChatGPT
and to MCP servers that open the browser last about an hour, and only one device may renew them: a second one that tried could end them for all. A
phone never does, as it sleeps too often. So once your computers are off for an hour, a phone that only borrows such a sign-in can't use it, and says so.

**Sign in on the phone as well**, once: **Settings → Model**, and **Settings → MCP Servers** for each of those servers. Groot keeps
that sign-in on the phone alone, beside the one the others share, and renews it there. Until you do, those pages and **Settings → Devices** tell you what is borrowed. A computer
that is often on by itself can have its own too: `groot chatgpt-login --here`, `groot mcp login <name> --here`. A model with a
key, and Google, need none of this. Nor does a phone with such a model among the [backup models](setup.md#choose-a-model): it
answers with that one meanwhile.

Some of what happens once waits for a computer: the morning briefing (it comes that day, once one is on), heads-ups and mail alerts, scheduled tasks, the timers of made
tools, answering on Discord, and learning from what you said. Reminders and timed to-dos ring on the phone.

### Who shows it

A master without banners, such as a box without a screen, still looks after reminders: a device that can show them does.

When two devices are cut off from each other, neither can tell whether the other is gone, and a reminder may ring on
both.

## One conversation

Ask on the Mac, close it, and ask "which one is cheapest?" on the Pi: it knows what you mean. A conversation goes on
wherever you ask next, for `GROOT_CONVERSATION_MINUTES`, as if you had never moved. Two devices can answer at the same time; what
you say next follows the question you asked last.

- **Where Groot speaks up.** Reminders, briefings and answers that took long go to the device you used last, and to all of them if that
  was over 10 minutes ago. **Settings → Notifications** (`GROOT_NOTIFY_WHERE`) can make it all of them always, or those you name. On
  a Mac, moving the mouse or typing counts as using it: the other devices learn when, never what.
- **One yes.** A card can be answered on any of your devices, and runs once, on the device that made it. If that one is away, Groot
  shows you the same thing as a new card. When the card is for a web page, the answer comes on the device where you said yes.
- **"Hey Groot" in a room with several.** The one that heard you loudest answers. They tell each other how loud it was,
  never what you said.
- **With [Voice ID](voice.md#voice-id)** a voice learned on one device is known on all, and each device has its own switch. If the one that heard
  you loudest doesn't recognize you, the next one that does answers, when you said Groot's name and the question in one breath. They
  tell each other yes or no, and nothing else about the voice. A device with Voice ID off answers anybody.

## Work for another device

When a device can't do something, one that can does it: the one there now that comes first in your order. You notice
nothing but the answer.

- **Claude Code and Codex.** A device without them hands the work over. Is none there that has it? Then it waits, is listed under
  **Settings → Devices**, and starts by itself once Groot is open there and on the device you asked at the same time. **Cancel** it there or with `groot devices cancel <id>`.
  After a week it is dropped, and you are told. Give an agent files that are on the device where you ask.
- **MCP servers.** Each of yours runs on every device where it starts. If its program is missing on one, the others do its
  calls. For a server that reads one machine's files, choose **Runs on: This Mac only** in **Settings → MCP Servers**, or
  `groot mcp runs-on <name> here`.
- **Skills** are on all of them. Each device works out new ones from what was done on it, so no device waits for another.
- **Made tools** run anywhere. One that reads a folder runs on the device where you approved the folder.

What is handed over is one call, never a conversation. The card with **Run** appears where you are, and the other device checks for
itself that you said yes to exactly that. If no answer comes back from a change, Groot asks no other device to do it too: it
tells you that it may have happened.

Your Mac is controlled only from that Mac. No device can click, type or look at the screen of another.
`GROOT_TAKES_WORK=false` keeps a device from doing work for the others.

## Remove one

- `groot devices remove "Office-Mac"`, or **Remove…** in Settings, on any other device. Those that
  are on hear of it within seconds, and the rest when they are next on. **Nothing on the removed device is deleted**: once
  it hears of it, it goes on by itself with all it has. Only the sign-ins that two devices can't both renew stay with the others, so sign
  in to ChatGPT and your MCP servers there again if you go on using it, unless it has sign-ins of its own. Both then ring the same reminders and answer the same
  Discord bot: turn off there what you don't want twice.
- **You no longer have it?** Choose **It's Lost**, or add `--lost`. Groot then also ends the sign-ins it holds, so you sign in once more on
  any device, and names the keys only you can change, such as a Discord bot's token. A sign-in the lost device kept to itself, as a phone does,
  is out of reach: end that one at OpenAI, or where the MCP server is from. Groot erases nothing on another device:
  what Groot knows stays on it, how your voice sounds included, as safe as that device's own disk. Turn on disk encryption, and erase a
  lost Mac or phone with Apple's Find My or Google's Find Hub.
- `groot devices leave` takes away the device you are on. It keeps everything, but for the same sign-ins.
- **Giving a machine away?** Remove it, then delete its data folder (`~/.groot`), or the app on a phone.

A removed device can come back only with a new code.

**Moving to a new machine.** Add it as a device, wait until it has everything, and remove the old one. Don't run a copy of the data
folder on a second machine: two devices would go by one name. One that was copied before it had others gets a name of its own when it joins,
and asks you to use the code once more.

## How they find each other

Devices connect straight to each other with [iroh](https://github.com/n0-computer/iroh), which is
open source. What they say is encrypted from one device to the other. A device's address is its
public key, so nobody can pretend to be one of yours.

On the same network they talk directly. On different networks, two devices behind home routers
can't find each other alone: a **relay** introduces them. Mostly they talk directly after that;
when no direct way is found, the relay passes the encrypted traffic on. It sees your devices'
keys and internet addresses, when they talk and how much, never what they say.

Choose under **Settings → Devices**, the same on each device:

| `GROOT_DEVICE_RELAY` | |
| --- | --- |
| `public` (default) | The free relays the makers of iroh run. They say these are for development and hobby use, and promise nothing about uptime. Your devices' keys and relay are also listed in iroh's public directory. |
| `own` | A relay you or a friend runs, at `GROOT_DEVICE_RELAY_URL`, with the word it asks for in `GROOT_DEVICE_RELAY_TOKEN`. Nobody else is contacted. |
| `none` | No relay. Devices find each other only on the same network. |

A device on its own connects to nobody, whatever is chosen.

Things to know:

- macOS may ask whether Groot may find devices on your local network. Say yes. A firewall on Linux
  must let UDP in for a direct connection; without it a relay still works.
- With no relay, a device is looked for where it was last seen. If your router gives both a new
  address at the same time, they can lose each other. Then leave and join again, or use a relay.

## Run a relay of your own

A relay is one small program that needs little power: a Raspberry Pi is plenty, for you and for
friends. It must be reachable from the internet:

- **A public address.** Your router must forward TCP 80 and 443 and UDP 7842 to the Pi. Some
  providers share one address among many homes (carrier-grade NAT); a relay can't run behind
  that. Rent a small server instead.
- **A name** that points to that address, such as `relay.example.com`. If your address changes,
  use a dynamic DNS service.

On the Pi:

1. Download `iroh-relay-…-aarch64-unknown-linux-gnu.tar.gz` from
   [iroh's releases](https://github.com/n0-computer/iroh/releases), and put the program inside at
   `/usr/local/bin/iroh-relay`.
2. Make up a long word, so that only you and your friends can use the relay:

   ```bash
   echo "IROH_RELAY_ACCESS_TOKEN=$(openssl rand -hex 24)" | sudo tee /etc/iroh-relay.env >/dev/null
   sudo chmod 600 /etc/iroh-relay.env
   ```
3. Write `/etc/iroh-relay.toml`. The certificate is fetched and renewed by itself:

   ```toml
   enable_quic_addr_discovery = true
   enable_metrics = false
   # The word itself is in /etc/iroh-relay.env.
   access.shared_token = []

   [tls]
   hostname = "relay.example.com"
   cert_mode = "LetsEncrypt"
   contact = "you@example.com"
   cert_dir = "/var/lib/iroh-relay"
   ```
4. Write `/etc/systemd/system/iroh-relay.service`:

   ```ini
   [Unit]
   Description=iroh relay
   After=network-online.target
   Wants=network-online.target

   [Service]
   ExecStart=/usr/local/bin/iroh-relay --config-path /etc/iroh-relay.toml
   EnvironmentFile=/etc/iroh-relay.env
   DynamicUser=yes
   StateDirectory=iroh-relay
   AmbientCapabilities=CAP_NET_BIND_SERVICE
   Restart=always

   [Install]
   WantedBy=multi-user.target
   ```
5. Start it: `sudo systemctl enable --now iroh-relay`. `journalctl -u iroh-relay` says how it goes.

Then on each device set *Connecting away from home* to **Through a relay of your own**, with
`https://relay.example.com` and the word. A friend's Groot does the same: a relay only
introduces devices, so theirs and yours never see each other.

## What keeps it safe

- The service itself still listens on this machine only. The connection between devices is a door
  of its own, open only once you have another device or are adding one.
- Only keys on your list are heard, and that is checked before anything they send is read, for
  every question. The one exception is a newcomer with a code that still works: it is heard only
  as far as asking to join, and gets in only when you say yes.
- Each device's private key is in `device-key` in its data folder, readable only by you, and never
  leaves it.
- A removed key never counts again, whoever still lists it. A device that is off when you remove
  another hears of it when it is next on, and until then would still talk to the removed one.
- A device can't ask as you, say yes for you or reach another's screen, mouse or keyboard.
- **Every device holds everything**, your sign-ins too. Turn on disk encryption on each (FileVault on a Mac, LUKS on Linux),
  and add only machines that are yours alone.

## When versions differ

Two devices with different versions of Groot may keep some things in different ways: one knows more about a to-do than the other, say.
They then stop sharing those rather than guess, and go on sharing the rest. **Settings → Devices** says what isn't shared with which
device. Nothing is lost by it. Both still answer, and still agree on who is master. Update both, and they catch up.

**Update all of them.** A Groot from 28 December 2026 or earlier erases all it has when it is removed from the others. One with this version
doesn't let such a one join, nor join it, and never tells it that it was removed. But two old ones still do that to each other: update each
before you remove any.
