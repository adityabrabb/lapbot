# The relay

Most people do not need this. The [normal way](../README.md) takes one line.

It has one limit: while the laptop is off, nobody answers. The relay does, because
something else stays on. The laptop writes its status into one row at Supabase,
and n8n answers Telegram from there. You run both yourself.

```mermaid
flowchart LR
    phone["📱 Telegram"]
    n8n["n8n<br/><i>allowlist + commands</i>"]
    db[("Supabase<br/><b>laptop_control</b><br/>one row")]
    agent["agent<br/><i>on the laptop</i>"]
    os["the OS<br/><i>idle · procs · battery</i>"]

    phone -->|"/status /shutdown /cancel"| n8n
    n8n -->|"read status<br/>set shutdown flag"| db
    agent -->|"push status every 15s"| db
    db -.->|"poll the flag"| agent
    agent -->|"power off"| os
    os -.->|"probe"| agent

    style db fill:#2d3748,stroke:#4a5568,color:#fff
    style agent fill:#276749,stroke:#38a169,color:#fff
```

The table is everything the two halves share:

| column | written by | what it's for |
| --- | --- | --- |
| `status` | agent | the line you see in Telegram |
| `last_seen` | agent | how n8n knows the agent died |
| `hostname` / `platform` | agent | which machine answered |
| `battery_percent` / `on_battery` | agent | it is a *laptop* bot |
| `agent_version` | agent | which build is actually running |
| `shutdown_requested` | n8n | the only thing that flows the other way |

`last_seen` matters more than it looks. A power cut kills the agent without
warning, and a row that stops updating is the only evidence — so n8n treats
anything older than 90 seconds as `⚪ offline` instead of cheerfully repeating
the last thing the laptop said before it died.

## Setup

### 1. Supabase

New project → SQL Editor → paste and run [`schema.sql`](schema.sql). It's
idempotent, so re-running it on an older install just adds the new columns.

Then Settings → API → copy the **Project URL** and the **service_role key**.
Not the anon key: RLS is on with no anon policy, on purpose. The service key
belongs on the laptop and in n8n, and nowhere near anything your phone runs.

### 2. Telegram

- **@BotFather** → `/newbot` → copy the token.
- **@userinfobot** → copy your numeric id. The bot obeys this id and ignores
  everybody else.

### 3. n8n

Import [`n8n-workflow.json`](n8n-workflow.json) (Workflows →
Import from File), then:

1. Replace `YOUR_CHAT_ID` in the **Is it me?** node.
2. Replace `YOUR-PROJECT` in the three HTTP Request node URLs.
3. Attach a **Telegram** credential, and a **Header Auth** credential carrying
   `apikey` and `Authorization: Bearer <service_role key>`.

```mermaid
flowchart LR
    t["Telegram<br/>Trigger"] --> me{"is it me?"}
    me -->|no| x["ignore"]
    me -->|yes| sw{"which<br/>command?"}
    sw -->|/status| get["GET the row"] --> stale["offline if<br/>last_seen > 90s"] --> r1["reply"]
    sw -->|/shutdown| p1["PATCH flag = true"] --> r2["reply"]
    sw -->|/cancel| p2["PATCH flag = false"] --> r3["reply"]
    sw -->|anything else| help["send the help text"]

    style x fill:#742a2a,stroke:#e53e3e,color:#fff
    style me fill:#744210,stroke:#d69e2e,color:#fff
```

### 4. The laptop

Install lapbot with the line from the [README](../README.md#install). When it asks
for a bot token, leave with Ctrl+C: here the token lives in n8n. Then make a folder
`.lapbot` in your home folder, and in it a file `settings.env` with these two lines:

```
SUPABASE_URL=https://YOUR-PROJECT.supabase.co
SUPABASE_SERVICE_KEY=paste-your-service-role-key-here
```

and start it, now and at every login:

```
lapbot start
```

A lapbot that runs from a clone, with an `.env` next to it, keeps working as well.

## Shutting down

```mermaid
stateDiagram-v2
    [*] --> Running
    Running --> Pending: flag is true
    Pending --> Running: flag went false (/cancel)
    Pending --> Pending: still counting<br/>(polls every 3s)
    Pending --> Off: grace expired
    Off --> [*]

    note right of Pending
        /status reports
        "shutting down in 18s"
    end note
    note right of Off
        clears the flag BEFORE powering off,
        so the machine doesn't boot up,
        read a stale true and kill itself again
    end note
```

While a shutdown is counting down, the laptop asks every 3 seconds instead of
every 15, so that a `/cancel` arrives in time.
