# neo: a chief of staff for your coding agents

Run Claude Code and Codex on an always-on Mac (the Mac mini), drive them from Slack,
and see every agent on that machine in one dashboard -- from your phone.

**On a Mac and just want to try it?** Install the [neo app](macos/README.md): a menu bar app with the
dashboard in a window, no Slack, Python or setup scripts needed.

```bash
curl -fsSL https://raw.githubusercontent.com/898anil/neo/main/macos/install.sh | bash
```

It uses what the tools already do natively and adds only the glue:

| Need | Native feature used |
|---|---|
| Run agents without API keys | the `claude` / `codex` CLIs you are logged into (your subscriptions) |
| Structured, step-by-step output | `claude -p --output-format stream-json`, `codex exec --json`, and each CLI's session transcript on disk |
| Agents that survive you closing the laptop, and that you can take over | [herdr](https://herdr.dev) (persistent terminals, agent state: working / blocked / done) |
| Continue a live Claude session on your phone | Claude Code **Remote Control** (`--remote-control`), opens in the Claude app |
| Remote access | Tailscale |
| Chat + push notifications | Slack (Socket Mode: no public URL) |

## Screenshots

The dashboard home, shown with demo data: what needs a decision, what changed since you last
looked, what is in flight, and the alert-to-fix loop.

| Light | Dark | Phone |
|---|---|---|
| ![Home, light](docs/screenshots/home-light.png) | ![Home, dark](docs/screenshots/home-dark.png) | ![Home on a phone](docs/screenshots/phone.png) |

## Using it

**From Slack** (any channel @neo is in):

| Message | What happens |
|---|---|
| `@neo <task>` | Default engine, headless. One message lists each step live; the answer follows as a reply. |
| `@neo claude <task>` / `@neo codex <task>` | Pick the engine. |
| `@neo cwd=~/path/to/repo <task>` | Pick the working folder. |
| `@neo live claude <task>` | A real interactive agent in herdr. The thread gets links to take over in the dashboard, the Claude app, or a terminal. |
| reply `@neo <message>` | Continue the same session. |
| `@neo stop` / `status` / `close` | Interrupt, check, or end the run. |
| `@neo approve` / `deny` / `keys 2 enter` | Answer a live agent waiting for approval. |
| `@neo remember <rule>` | Your own rule: every agent started for you after that knows it. |
| `@neo remember in <repo>: <rule>` / `@neo remember for team: <rule>` | A note for everyone working in that repo / a rule for everyone's runs (team: owner only). |
| `@neo memory` | Show what neo remembers for you (the owner sees everything). |
| `@neo settings` / `@neo set my style bullets, short` | Your own settings: `style`, `repos`, `channels`, `engine`, `model`, `name`. No value clears one. |
| `@neo set role @person prs-only` | Owner only: `full`, `prs-only` or `read-only` (see *People* below). |
| `@neo watch add <name> every 60: <what to check>` / `watch remove <id>` | Your own read-only watch; findings go to your DM (3 each). |
| `@neo help` | This list. |

**Push notifications.** The bot DMs you when *any* agent on the machine -- including ones
you started yourself in herdr -- is waiting for approval, ends its turn with a question,
or finishes a task that took over a minute. Each DM links to the agent in the dashboard
and, for Claude, in the Claude app. (Agents started from a Slack thread report in that
thread instead.) Tune with `NEO_NOTIFY_USER`, `NEO_NOTIFY_MIN_WORK_SECONDS`, `NEO_NOTIFY=0`.

**Your day, from the phone** (the dashboard, installable to the home screen):

| Tab | What it gives you |
|---|---|
| **Now** | One sentence: what needs you. The **Today** brief (written every weekday at 08:30 from your calendar, mail, Slack, GitHub, Sentry and agents; *Refresh* any time). Approvals and questions with Approve / Deny / inline reply. What's working. |
| **Agents** | Every herdr agent on the Mac mini, yours and neo's, with what each said last. Tap for the chat, the live terminal, and quick replies. |
| **Work** | Pull requests waiting for your review and your own PRs with CI and review state. *Review with Claude*, *Fix CI with Claude* (a live agent in its own worktree that asks before pushing), *Merge* (approved + green only, tap twice). |
| **History** | Every task with its cost; today's and this week's spend; Claude's 5-hour and weekly limit usage; **search every Claude and Codex conversation on the machine** and *continue* any of them as a live agent. |
| **+** | Start a task: Claude or Codex, live or in the background, in a folder or **on a new branch** (a fresh worktree off main). |

**Default agent.** The gear on Now (or `@neo default codex` / `@neo default claude` in Slack) sets the agent
used when you don't name one: Slack mentions, +, PR reviews and fixes, and work on findings. It is stored in
`settings.json` and wins over `NEO_DEFAULT_ENGINE`.

**Forward to the owner's Codex.** Set `NEO_OWNER_FORWARD_USERS` to a comma-separated list of Slack user
IDs to forward their headless Slack tasks directly to Codex in the owner's Linux account. This does not
check the requester's model logins; the requester is still identified on the run and gets its answer in
the original thread. These runs can access the owner's files and credentials and use the owner's Codex
allowance. Only full-role people can use this route; restricted roles retain their existing enforcement.
People can be added to the list; alternatively, set `NEO_OWNER_FORWARD_NEW_USERS=1` to also forward
full-role people without an existing Neo account. Restart Neo after changing these settings.

**Claude quota fallback.** Set `NEO_CLAUDE_CODEX_FALLBACK=1` to route full-role, headless Slack tasks
to Codex while the shared Claude login is known to be quota-limited. Neo announces the switch and starts
a new Codex session using the Slack thread as context. The first request that discovers the limit can fail;
send it again after the rejection is recorded. Existing Codex threads continue on Codex; new threads use
Claude again after its recorded reset. Personal Claude logins and restricted roles are not switched. Live
agents, scheduled work, and Claude-only features are not covered by this fallback.

Codex must be installed and authenticated in the execution account. With per-person Linux accounts,
Neo can lend `NEO_SHARED_OPENAI_KEY` when a person has no Codex login; this is separately billed API
usage. To use a managed company Codex workspace instead, configure [Codex workload identity federation](https://developers.openai.com/api/docs/guides/workload-identity-federation),
then pass its required environment variables to the execution accounts using `NEO_ACCOUNT_ENV` and
ensure each can read a current identity-token file. Federation is a workspace-enabled beta and requires
an identity provider and token renewal; setting this flag does not set up authentication. Workload identity
variables take precedence over stored Codex logins, including a person's own login. Protect the token file
and its directory, and grant access only to trusted workloads.

**Watches** (Work tab) are standing checks on a schedule: *Sentry* (new and regressed production issues) is on
by default every 2 hours in work hours (Mon-Fri 08:00-20:00), and so is *Production errors* (`gcloud logging`
on the project in `NEO_GCP_PROD_PROJECT`) when that is set; *CI on main* (the `NEO_GITHUB_ORG` repositories, or
those under the working directory) is there but off. The built-in watches are written to `watches.json` the
first time; edit them on the Work tab after that. Add your own in plain words. Each check is a
headless Claude run that **can only read** (its tools are limited with `--allowedTools`; Sentry's
`update_issue` is refused; add more read tools with `NEO_WATCH_TOOLS`) and answers in a fixed JSON shape
(`--json-schema`), so every finding has a severity, what and impact, evidence, a link, the repo, and a
suggested next step. The same problem is recognised across checks by its key and never reported twice.

New findings appear on **Now** (*Start working on it* opens + pre-filled: your default agent, live, on a new
branch in the right local clone, with the suggested fix as the task; *Dismiss* when handled) and in Slack
(non-low severity only; reply `@neo live fix 1` in that thread). `@neo watches` lists what is open. The
morning brief includes open findings.

Also: a Slack ping when an agent has shown no activity for 15 minutes while working (`NEO_STUCK_MINUTES`),
and optional **automatic RCA**: set `NEO_AUTO_RCA_CHANNELS` to alert channel ids and every new alert gets
a Claude RCA in its thread (repeats within 30 minutes are skipped; `NEO_AUTO_RCA_DAILY_MAX`, default 10).
The brief's time is `NEO_BRIEF_AT` (default 08:30, weekdays; `off` to disable); its instructions are in
`prompts/brief.md`, and every agent's standing instructions in `prompts/slack-agent.md`.

**Connect Slack for Claude.** In your own Claude account, open Customize (or Plugins) → Connectors,
connect Slack, and sign in to the same Claude account in neo (`connect my claude`). Say `connect my slack`
to neo for these instructions. Claude can then use the Slack connector within the permissions you authorize;
neo checks the connector in your own account when you say `connect my slack`. Claude and workspace policies may restrict access. Codex and Claude
can still read the Slack conversation where a task started via the bot. The Slack bot itself still needs its
bot and Socket Mode tokens. Slack connector access may include DMs depending on the permissions granted.
For personal access, use your own Claude account; a shared Claude login is not a personal Slack connection.
Restricted neo roles may block the connector.

**Doppler and Sentry access.** Each person's own Doppler login or Sentry token takes precedence. When they
have none, neo can use the owner's Doppler login and the Sentry token the owner connects on neo's Home tab.
The Sentry token enables the Sentry MCP server for Claude runs. A person's connected Claude Sentry connector
takes precedence over the owner's token; if its status cannot be checked, neo does not guess. The shared
Doppler token lets users access secrets allowed to the owner's account. Shared credentials are only passed to
regular runs, not sign-ins or runs that explicitly refuse lending. Sentry's token needs the scopes required
for the Sentry MCP tools. Neo does not currently wire the token-based Sentry MCP into Codex runs.

**Voice notes.** Record a Slack voice clip in a DM to neo, in a thread neo is working in, or with
`@neo` typed beside it. neo transcribes it on this machine, posts what it heard, runs it like a typed
mention, and replies with text plus a spoken clip. Speech-to-text is mlx-whisper (`NEO_STT_MODEL`,
default `mlx-community/whisper-large-v3-turbo`) in its own venv; text-to-speech is macOS `say`
(`NEO_TTS_VOICE`, default Samantha; download a Premium voice in System Settings → Accessibility →
Spoken Content for a better one). The app needs the `files:read` and `files:write` scopes. One-time setup:

```bash
uv venv -p python3.12 ~/.neo/voice/venv
uv pip install -p ~/.neo/voice/venv/bin/python mlx-whisper imageio-ffmpeg
```

## Memory

Every Claude or Codex session starts blank, so you end up re-explaining the same things: which
service is flaky, what was already tried, the rule you set last week. neo keeps a memory of its own,
outside any one agent, so it survives switching between Claude and Codex.

**What it learns from.** Mostly two things:

- *Mistakes.* When a session you drove fails, only half works, or you correct the agent, neo writes a
  one-line lesson: what went wrong and what to do instead ("Prod checks fail without the prod exit
  node: set it first"). Routine work that went fine leaves nothing behind.
- *What you tell it.* Rules, preferences, decisions and corrections from your own messages, kept close
  to your words, or added directly with `@neo remember ...`.

Both come out of the call neo already makes to summarise each finished session (the decision card),
so learning costs no extra model call. Only sessions you drove can write memory: live agents and tasks
you start from Slack or the dashboard. Automatic alert investigations, the mentions check and
scheduled watches read other people's text, so they never write to it.

**Where it lives.** Plain Markdown in `NEO_MEMORY_DIR` (default `~/.neo/memory`), so you can read,
edit, delete and version it like any notes:

```
~/.neo/memory/
  me.md              your rules, preferences and decisions
  lessons.md         mistakes: what went wrong, what to do instead
  repos/<repo>.md    rules and lessons that only hold in one repository
```

Each entry is one bullet, with its date and source in a hidden comment:
`- Run migrations with make migrate <!-- 2026-10-11 rule slack:C123/1791.2 -->`

**How agents get it.** When neo starts any agent, it adds a short memory section (about 6,000
characters at most) to the agent's standing instructions: your rules, then notes for the repository
it works in (worktrees count as their repo), then the newest lessons. Claude gets it as a system
prompt, Codex at the top of its first message. Memory is notes, not orders: the agent is told that
your current request wins over anything remembered. See it on the dashboard (History, *What neo
remembers*) or with `@neo memory`. A failed memory write never affects the task.

Not to be confused with search: History also searches every Claude and Codex transcript on the
machine and lets you continue any of them.

## People

Everyone on `ALLOWED_USER_IDS` can use neo; one of them is the owner (`NEO_OWNER_USER`, else
`NEO_NOTIFY_USER`). Each person has their own memory and settings, so one person's rules never reach
another's runs:

```
~/.neo/memory/team.md            rules for everyone's runs (`remember for team: ...`, owner only)
~/.neo/memory/me.md              the owner's own rules
~/.neo/memory/people/<id>.md     each other person's own rules
~/.neo/memory/lessons.md, repos/ shared by everyone (coding lessons and repo notes)
~/.neo/people/<id>.json          each person's settings (0600)
```

A run started for someone gets a *Who is asking* section (their name, answer style, usual repos and
channels, limits), then the team rules, their own rules, and the shared notes and lessons. Rules
a finished session proposes go to the file of the person who asked for it. A thread's session is
only continued by the person who started it; anyone else who mentions neo there gets a session of
their own beside it, with the thread so far as context (so threads started before this change begin
a fresh session for anyone but the owner). Only the owner answers their own agents and live sessions
(and a live session's starter theirs).

Roles, set by the owner (`@neo set role @person <role>`; no role means `full`, the owner is always
`full`). Everyone still runs with the owner's logins until each person has their own sandbox, so
these are guard rails, not isolation:

- `full`: as before.
- `prs-only`: may get code changed and PRs opened. The brief forbids merging, approving, PMR,
  deploying, prod and infra changes, and sending mail or Slack as the owner; runs also get a
  `--disallowedTools` list for those commands and for the owner's mail, calendar, Drive and Slack.
  Restricted roles always run Claude (Codex has no way to deny tools). No live agents, no
  approving, pausing, or stopping someone else's run, and their sessions add no shared lessons or
  repo notes (their rules stay in their own file).
- `read-only`: runs without the owner's Claude settings (whose allow list lets edits, pushes and
  merges through) and may use only the read-only tools the watches use. Watches people add for
  themselves run the same way.

**The dashboard** (phone-first, one page):

- *Needs you*: agents waiting for approval (Approve / Deny) or asking a question (reply inline)
- *Agents*: every herdr agent on the machine (yours and the bot's): state, repo, what it said last
- *Agent page*: full step-by-step timeline from its transcript, live terminal screen, reply box,
  Esc to interrupt, links to the Slack thread and the Claude app
- *Headless runs*: every `claude -p` / `codex exec` run, with a live timeline, follow-ups and stop
- *+ New*: start a live or headless task

## Install / update (on the Mac mini)

```bash
cd ~/Documents/projects/slack-claude-bot
cp .env.example .env    # first time only: add SLACK_BOT_TOKEN, SLACK_APP_TOKEN, ALLOWED_USER_IDS
deploy/install.sh
```

The installer is idempotent: it installs herdr if missing, the Python dependencies,
runs the tests, sets up dashboard access (below), and (re)loads the launchd agent
`com.neo.slack-bot` (set `NEO_LAUNCHD_LABEL` in `.env` to use another label). Logs: `~/Library/Logs/neo-slack-bot.log`.

To update after pushing changes from a laptop: `ssh mini 'cd ~/Documents/projects/slack-claude-bot && git pull --ff-only && deploy/install.sh'`.
Runtime state (`runs/`, the `*.json` state files, `.env`, `private/`) is gitignored, so a pull never touches it.

### Dashboard access

The installer tries, in order:

1. **Tailscale Serve** (preferred): `https://<mini>.<tailnet>.ts.net`, HTTPS, signed in by your
   Tailscale identity (`COS_TAILSCALE_USERS`). Needs Serve enabled for the tailnet (one-time
   admin step; the installer prints the link) and the tailnet policy to allow port 443 to the mini.
2. **Fallback**: listens on the mini's Tailscale address only (never the LAN), port 8788, with
   `COS_TOKEN`. Open `http://<mini>.<tailnet>.ts.net:8788/?token=<COS_TOKEN>` once on each device;
   it is remembered for 30 days. The tailnet policy must allow that port.

If the tailnet policy only allows SSH, use a tunnel from a laptop:
`ssh -N -L 8788:<mini tailscale ip>:8788 mini`, then open `http://localhost:8788/?token=...`.

## How it works

```
Slack ─┐                                  ┌─ headless: claude -p / codex exec (JSON stream)
Dash  ─┼─▶ app.py (Socket Mode) ─▶ cos/ ──┤
       │                                  └─ live: herdr session "neo" ── Claude / Codex TUI
       │                                        ├─ herdr state: working / blocked / done
       │                                        ├─ transcript on disk (~/.claude, ~/.codex)
       │                                        └─ Remote Control link (Claude app)
       └── monitor: every herdr agent (all sessions) ─▶ Slack DM when one needs you
```

- `app.py` -- Slack handler, live-thread bridge, notification monitor, serves the dashboard.
- `commands.py` -- message grammar and the Slack progress renderer.
- `sessions.py` -- Slack thread -> run mapping.
- `cos/events.py` -- Claude/Codex stream and transcript lines -> one event format.
- `cos/runner.py` -- headless runs; `cos/interactive.py` + `cos/herdr.py` -- live runs.
- `cos/fleet.py` -- everything on the machine: all herdr agents, their transcripts, runs.
- `cos/watches.py` -- watches and findings; `cos/settings.py` -- choices made from the dashboard.
- `cos/server.py` + `cos/static/index.html` -- the dashboard. `python -m cos` is also a CLI.
- `cos/zeroshot.py` -- `python -m cos zeroshot start|status|wait`: a code change written by one agent
  and accepted by independent reviewers ([zeroshot](https://zeroshot.sh)) before neo opens the PR.
  Needs `npm install -g --prefix ~/.local @the-open-engine-company/zeroshot`; per-repo review rules
  go in `private/zeroshot/<repo folder>.md`.

Live runs use their own herdr session (`neo`); your own agents stay in your default session
and are shown and controllable, never restarted. Attach: `herdr session attach neo`.

Tests: `poetry run python -m unittest discover -s tests`

## Security

- `ALLOWED_USER_IDS` is the gate for Slack; never leave it empty in a shared workspace.
- Slack-started agents default to `NEO_MODE=full`: Claude and Codex run without approval prompts
  in headless and live modes, and live Codex also bypasses its sandbox and hook-trust prompt.
  In other modes, headless Codex applies the `edit`/`readonly` sandbox policy; live Codex omits
  bypass and keeps its CLI permissions. Claude receives the corresponding permission-mode setting
  in both runtimes.
- Thread text is passed to agents as context: treat alert/bot messages as untrusted input.
- The dashboard can start and steer agents. It only answers localhost, allowed Tailscale
  logins, or `COS_TOKEN`; cross-site requests are refused. Rotate the token by deleting
  `COS_TOKEN` from `.env` and rerunning the installer.

`neo_viewer.py` / `neo-logs` read the older `transcripts/*.log` files from the Codex-only
version; everything since is in `runs/` and the dashboard.

## License

MIT. See [LICENSE](LICENSE).
