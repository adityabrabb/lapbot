# lapbot

**Turn your laptop off from bed.** Or ask it what it is doing over there.

![In bed at 03:07, the laptop across the room is still on. On the phone: /shutdown, and the answer "Powering off in 30s". Then the screen goes black and only the moon is left.](docs/lapbot.webp)

lapbot is a Telegram bot that lives on your laptop. One line installs it, your
phone scans a code, done. No server, no account anywhere, no open ports.

```
you   /status
bot   🟢 active (firefox) · running: steam · battery 34% discharging [thinkpad]

you   /shutdown
bot   🔌 Powering off in 30s. Send /cancel if that was a mistake.
bot   💤 Powering off now.
```

## Install

**Windows**, in PowerShell or the command prompt:

```
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/adityabrabb/lapbot/main/install.ps1 | iex"
```

**Linux and macOS**, in a terminal:

```
curl -LsSf https://raw.githubusercontent.com/adityabrabb/lapbot/main/install.sh | sh
```

You need nothing else, not even Python. It asks three things:

1. **A bot.** Send `/newbot` to [@BotFather](https://t.me/BotFather) and paste the
   token it gives you.
2. **Your phone.** Point its camera at the code on the screen and press START. From
   then on the bot obeys your account and ignores everybody else.
3. **Start at login?** Say yes and forget about it.

The same line again updates lapbot and keeps your bot.

## Use

| send | and the laptop |
| --- | --- |
| `/status` | says whether you left it active, idle, downloading or rendering, and how the battery is |
| `/shutdown` | powers off after 30 seconds |
| `/cancel` | stays on after all |

On the laptop itself there is a `lapbot` command:

| | |
| --- | --- |
| `lapbot stop` | stop, and do not start at login any more |
| `lapbot start` | run in the background, now and after every login |
| `lapbot setup` | connect another phone or another bot |
| `lapbot --practice` | try everything without really powering off |
| `lapbot --probe` | show what lapbot can see on this laptop |
| `lapbot uninstall` | stop, and forget the bot |

## Good to know

- **While the laptop is off or asleep, nobody answers.** A `/shutdown` that it hears
  more than a minute late is not carried out, so it never turns itself off in the
  morning because of last night.
- **Unsaved work.** On Windows and macOS a program with unsaved work can hold up the
  shutdown, and lapbot tells you when that happens. Linux powers off without asking.
- **Two laptops need two bots.** Telegram gives each message to one of them only.
- **What leaves the laptop** is the answer to your own `/status`, and it goes to
  Telegram. It names the program in front. The bot's token stays in `.lapbot` in your
  home folder.
- **macOS** has only been tested on GitHub's machines so far, not on a real MacBook.
  If something is off on yours, please [open an issue](https://github.com/adityabrabb/lapbot/issues).

How it decides, and why it does not turn itself off by mistake, is in
[docs/how-it-works.md](docs/how-it-works.md). The settings, like the length of the
countdown, are in [.env.example](.env.example).

## Remove

```
lapbot uninstall
uv tool uninstall lapbot
```

Then send `/deletebot` to @BotFather.

## Versions

- **v2** is this one. It runs on the laptop alone.
- **[v1](https://github.com/adityabrabb/lapbot/tree/v1)** is the first one. It needs
  n8n and Supabase, and can answer even while the laptop is off.

## Work on it

```
git clone https://github.com/adityabrabb/lapbot
cd lapbot
pip install -e ".[dev]"
pytest
ruff check .
python -m lapbot --practice
```

The tests bring their own Telegram, and they never power anything off.

MIT, see [LICENSE](LICENSE).
