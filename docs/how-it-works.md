# How it works

lapbot asks Telegram "anything new?" and Telegram keeps that question open until
there is something to say, or 25 seconds have passed. Then lapbot asks again. So
the laptop only ever makes calls to the outside. Nothing has to find it, no port
is open, and hotel wifi is as good as the wifi at home.

```mermaid
flowchart LR
    phone["📱 your phone"] -->|"/status /shutdown /cancel"| telegram["Telegram"]
    lapbot["lapbot<br/><i>on the laptop</i>"] -->|"anything new?"| telegram
    telegram -.->|"messages"| lapbot
    lapbot --> system["the system<br/><i>idle · programs · battery</i>"]

    style lapbot fill:#276749,stroke:#38a169,color:#fff
```

## Who may ask

During the setup, the laptop shows a code that is made up on the spot and works
once. The account that sends it back becomes the owner. Messages from everybody
else are ignored without an answer, and so are messages in groups.

## Shutting down

`/shutdown` starts a countdown of 30 seconds, and `/cancel` stops it. A laptop
that turns itself off at the wrong moment is worse than no bot, so there are a
few more rules:

- A `/shutdown` that is more than a minute old when lapbot reads it is refused.
  It was meant for last night, not for the laptop you have just opened.
- `/cancel` always counts, however old it is.
- When the countdown is over, lapbot looks for messages once more, and only powers
  off when there is nothing new from you. That is the last chance for a `/cancel`,
  and it makes Telegram forget the `/shutdown`. Otherwise the laptop would read it
  again after the restart, and turn itself off again.
- When it loses contact, or somebody closes the lid, and it is back more than a
  minute after the end of the countdown, it stays on and tells you so.
- Two minutes after powering off it should be gone. If it is not, it tells you.

## What "status" means

Four states, checked in this order. The first match wins.

```mermaid
flowchart TD
    start(["/status"]) --> measure["measure everything:<br/>processes · network · idle · battery"]
    measure --> render{"a render process<br/>is running?"}
    render -->|yes| r["🎬 rendering"]
    render -->|no| down{"downloading faster<br/>than the threshold?"}
    down -->|yes| d["⬇ downloading"]
    down -->|no| idle{"no input for<br/>5 minutes?"}
    idle -->|yes| i["😴 idle"]
    idle -->|"no, or can't tell"| a["⌨️ active (foreground app)"]

    style r fill:#744210,stroke:#d69e2e,color:#fff
    style d fill:#2a4365,stroke:#4299e1,color:#fff
    style i fill:#4a5568,stroke:#718096,color:#fff
    style a fill:#276749,stroke:#38a169,color:#fff
```

Everything is measured *before* anything is decided. That ordering is
deliberate: the network rate is a delta between two samples, so skipping the
measurement on a tick that returns early makes the *next* tick's rate wrong.

"can't tell" is a real answer. If the platform can't determine idle time the
agent reports `active` rather than guessing — which happens more than you'd
think, for the reason below.

## Seeing that nobody is there, on Linux

X11 has one good answer. Wayland has no portable answer at all — each
compositor family does its own thing, and some expose nothing.

So the agent tries a chain at startup and keeps the first backend that works:

```mermaid
flowchart TD
    s(["startup"]) --> x{"XScreenSaver<br/><small>X11</small>"}
    x -->|works| xw["✅ exact, cheap"]
    x -->|"no DISPLAY,<br/>or XWayland"| m{"Mutter IdleMonitor<br/><small>GNOME, D-Bus</small>"}
    m -->|works| mw["✅ exact, cheap"]
    m -->|"not GNOME"| k{"org.freedesktop.ScreenSaver<br/><small>KDE, D-Bus</small>"}
    k -->|works| kw["✅ exact, cheap"]
    k -->|"not KDE"| e{"/dev/input/event*<br/><small>any compositor</small>"}
    e -->|"in the 'input' group"| ew["✅ exact<br/><small>COSMIC, Hyprland, bare TTY</small>"]
    e -->|"permission denied"| l{"logind IdleHint<br/><small>systemd</small>"}
    l -->|works| lw["⚠️ coarse<br/><small>session-level only</small>"]
    l -->|nothing| n["❌ no idle detection<br/><small>says so, and never reports 'idle'</small>"]

    style xw fill:#276749,stroke:#38a169,color:#fff
    style mw fill:#276749,stroke:#38a169,color:#fff
    style kw fill:#276749,stroke:#38a169,color:#fff
    style ew fill:#276749,stroke:#38a169,color:#fff
    style lw fill:#744210,stroke:#d69e2e,color:#fff
    style n fill:#742a2a,stroke:#e53e3e,color:#fff
```

`lapbot --probe` shows which one your laptop picked:

```
$ lapbot --probe
lapbot 0.3.0
platform      : linux (COSMIC/wayland, idle: evdev)
idle seconds  : 0.0
foreground    : unavailable
status        : active · running: firefox
```

**About the `/dev/input` backend.** It's the only thing that works on
compositors with no D-Bus idle service, because it sits below the display
server entirely. It watches the input devices for *readability* and throws the
bytes away without decoding them — it never learns which keys you pressed,
only that you pressed one. It needs group membership:

```bash
sudo usermod -aG input $USER   # then log out and back in
```

Without it you fall back to logind, which only flips at the session idle
timeout — fine for "is anyone there", useless for a 5-minute threshold.

**Foreground app** has the same problem and fewer answers: Hyprland and sway
can be asked, X11 can be asked via `xprop`, and GNOME/KDE/COSMIC on Wayland
deliberately don't expose it. When it can't be determined the status just says
`active` without the app name.

| | idle time | foreground app | shutdown |
| --- | --- | --- | --- |
| Windows | `GetLastInputInfo` | `GetForegroundWindow` | `shutdown /s` |
| macOS | `ioreg` HIDIdleTime | `osascript` | `osascript` |
| Linux / X11 | XScreenSaver | `xprop` | `systemctl poweroff` |
| Linux / GNOME | Mutter D-Bus | — | `systemctl poweroff` |
| Linux / KDE | ScreenSaver D-Bus | — | `systemctl poweroff` |
| Linux / sway · Hyprland | `/dev/input` | `swaymsg` · `hyprctl` | `systemctl poweroff` |
| Linux / COSMIC · other | `/dev/input` | — | `systemctl poweroff` |

## Starting at login

`lapbot start` uses what each system has for this. None of them needs an
administrator, and `lapbot stop` takes it out again.

| | how | log |
| --- | --- | --- |
| Windows | the `Run` key of your account in the registry | `~/.lapbot/lapbot.log` |
| macOS | a LaunchAgent | `~/.lapbot/lapbot.log` |
| Linux | a systemd user service | `journalctl --user -u lapbot` |

It has to run as you, not as a system service, because only your own session
knows how long the keyboard has been quiet.

## The files

```
lapbot/
├── cli.py           the `lapbot` command
├── wizard.py        the setup: a bot, a phone, a place at login
├── direct.py        the loop, and the countdown
├── telegram.py      the few calls to Telegram
├── background.py    starting at login, on three systems
├── home.py          ~/.lapbot, and the lock against a second copy
├── qr.py            the code on the screen
├── config.py        reading the settings
├── probes.py        what the laptop is doing, as one line of text
├── agent.py         the loop of the relay
├── store.py         the relay's row in Supabase
└── platforms/       the questions every system answers in its own way
```
