# neo: a chief of staff for your coding agents

![neo: a chief of staff for my coding agents](docs/images/blog-header.png)

neo runs Claude Code and Codex agents on a machine that is always on. You talk to them from Slack or
from a dashboard on your phone. neo also watches every agent on that machine and only interrupts you
when one of them actually needs you.

Two things set it apart:

- **It learns as it works.** Every mistake and every correction becomes a lesson that the next
  agent starts with, whether that agent is Claude or Codex. You teach it once.
- **Every person gets their own neo, and the neos talk to each other.** Your neo can ask a
  teammate's neo a question or hand it a task, without anyone sharing logins or access.

![One week with neo: 1,213 jobs, 1,103 background runs, about 100 live sessions, 70 merged PRs](docs/images/stats-week.png)

**[▶ Play the 3-minute game](https://898anil.github.io/neo/play/)**: run 8 agents with a limited attention budget, then switch on neo one
feature at a time and see what changes.

The story of why and how it was built: **[I Built a Chief of Staff for My Coding Agents](https://medium.com/@anil.k.nayak8/i-built-a-chief-of-staff-for-my-coding-agents-f67cab6ae975)**.
The rest of this page explains why this matters, then how it works.

---

## The problem: agents are cheap, your attention is not

![The goal: use human cognitive energy efficiently](docs/images/quote-goal.png)

There are two kinds of tokens in AI-assisted work.

- **Machine tokens** are what Claude and Codex spend. They are cheap, they refill every few hours,
  and you can buy more.
- **Human tokens** are your attention. You get a fixed number each day: a few hours of real focus
  and a limited number of switches between tasks before you get tired. They don't refill on a
  timer, and you can't buy more.

Coding agents have made machine tokens very productive. But every agent you run also costs you
human tokens, mostly in small amounts you don't notice:

| What the agent makes you do | Human tokens it costs |
|---|---|
| Check whether it's done yet | A context switch, often for nothing |
| Answer a permission prompt it's stuck on | You have to be at that terminal, at that moment |
| Explain the same things again in a new session ("staging is flaky", "run migrations with make") | Re-explaining what you already said |
| Read a long transcript to find out what happened | Reading time, when one sentence would have done |
| Keep a laptop open so the session doesn't die | You're stuck at your desk |
| Look through Sentry, CI, PRs and Slack to decide what to work on | Triage before any work starts |
| Remember which of five agents was doing what | Working memory, which is the most limited resource you have |

![I was checking terminals, continuously](docs/images/quote-terminals.png)

![Before: twenty sessions that all look the same. With neo: sorted into needs me, working, can wait](docs/images/blog-terminals.png)

Run three agents and you spend more time looking after them than you save. **The bottleneck is no
longer how fast code gets written. It's how much of the human's attention the agents use up.**

## The idea: spend machine tokens to save human tokens

neo's one rule is to **turn work that needs a human into work a machine can do**, wherever that's
safe. Every feature is a trade: spend some machine tokens so you spend fewer human ones.

| Human cost | What neo does instead | Why this works |
|---|---|---|
| Checking whether agents are done | It watches every agent and DMs you only when one is blocked, asks a question, or finishes long work. A small model decides whether a finished turn is worth telling you about. | Interruptions you get are ones you need. Silence means things are fine. |
| Being at the terminal for approvals | Approve, deny or reply from Slack or your phone. | The agent waits for a tap, not for you to get back to your desk. |
| Re-explaining context | **Memory**: rules you gave and lessons from mistakes are added to every new agent's instructions, for Claude and Codex alike. | You say a thing once. |
| Reading long transcripts | Each finished session gets a short card: what changed, what's left, what needs you. | You read one sentence, and the transcript is there if you want it. |
| Keeping a laptop open | Agents run on an always-on server inside persistent terminals ([herdr](https://herdr.dev)). | Close the laptop. The work continues, and you can pick it up from anywhere. |
| Triage | **Watches** check Sentry, prod logs and CI on a schedule, in read-only mode, and turn what they find into ranked findings with a "start working on it" button. The **morning brief** sums up the day. | The search runs before you sit down. You make the decision, not the search. |
| Tracking many agents | One dashboard lists every agent on the machine, including ones you started by hand. | The machine holds the state, so you don't have to. |

A few principles follow from this, and they explain most of the design choices in the code:

1. **Interrupt only when a human is truly needed.** A notification costs the reader a context
   switch. A missed notification costs a blocked agent. neo always pings for approvals, questions
   and stuck agents. For finished work, a small model reads the agent's last message and decides
   whether you need it (`cos/notify_judge.py`). If the model fails, you get the ping.
2. **Say it once.** Anything the human has already said (a rule, a preference, a correction) should
   never have to be said again. That's what memory is for.
3. **Summarise, but keep the source.** Show one line first and keep the full timeline one tap away.
4. **The machine does the searching, the human decides.** Watches and briefs collect and rank. They
   never act (their tools are read-only). Fixing something always starts with a person tapping a button.
5. **Use what the tools already do.** neo adds glue, not a new agent. It uses the `claude` and
   `codex` CLIs you're already logged into, their JSON output, their transcripts on disk, Claude's
   Remote Control, herdr, Tailscale and Slack Socket Mode. When those tools improve, neo improves too.

![Think of yourself as a queue: L = λW](docs/images/quote-queue.png)

## What makes neo different

### A memory that updates itself

Most agent setups have no memory, or one you have to keep up to date by hand (a `CLAUDE.md` you
remember to edit, a notes file you forget about). neo's memory keeps itself up to date:

- **It learns from mistakes.** When a session fails, only half works, or you correct the agent, neo
  writes a one-line lesson: what went wrong and what to do instead. The next agent in that repo
  starts with it, so the same mistake doesn't cost you twice.
- **It learns from what you say.** Rules, preferences and decisions in your messages ("always open
  a draft PR", "never touch the billing service on Fridays") are saved close to your words.
- **It costs nothing extra.** Lessons come out of the summary neo already writes when a session
  ends, so learning needs no extra model call.
- **It works across Claude and Codex.** The memory belongs to neo, not to one tool, so it carries
  over when you switch.
- **It's plain Markdown.** You can read it, edit it, delete lines and put it in git. Nothing is
  hidden in a database.
- **It stays tidy.** It skips work that went fine, so it doesn't fill up with noise. Each person
  has their own rules, each repo its own notes, and on a team the owner approves what goes into
  shared memory.

![Recording the failure is useful only if it changes subsequent behavior](docs/images/quote-memory.png)

The more you use neo, the less you have to explain. See [Memory](#memory) for details.

### neo talks to neo

On a team, everyone has their own neo with their own logins and their own work. Sometimes your
neo is missing something a teammate has: how their service works, access to their repo, a fix
only they can make. Normally you'd stop and message that person, then wait for them to have time.
Instead, **your neo asks their neo**:

```
You:          @neo why does the export job time out for big accounts?
Your neo:     (checks your repos, can't find the export service)
              → asks Sam's neo: "Why does the export job time out? I checked X and Y."
Sam's neo:    (reads Sam's repo in a read-only run, follows Sam's sharing policy)
              → "It pages 500 rows at a time and the gateway cuts off at 60s. See exporter/batch.py."
Your neo:     answers you, with the source
Sam:          gets a one-line note that their neo answered a question from yours
```

It can also hand over **work**: "Sam's neo, please fix the timeout in the exporter." Sam's neo
accepts, declines, or asks Sam. Then it does the work in Sam's own account and both neos report
back when it's finished.

It's safe because it never shares access. No neo borrows another person's logins:

- Each neo answers with **read-only** tools, in its own account, following a policy its owner
  writes in plain words ("answer questions about my repos, ask me before sharing anything about
  customers").
- Who is asking is proven by the run's token, not by what the request says.
- Replies are checked for secrets before they leave. Anything doubtful goes to the person.
- The person is told about every exchange, so nothing happens behind their back.

Your teammates don't get interrupted by questions their neo can answer, and you don't wait for
them. This needs a team server with per-person accounts (`NEO_ACCOUNTS=1`). See [Agent to agent](#agent-to-agent) for details.

## Who it's for

One person can run it for themselves. A team can run it on a shared Linux server
(`NEO_ACCOUNTS=1`), where each teammate gets their own neo running in their own Linux account, with their
own logins, memory, settings, watches, brief and dashboard. Nobody sees someone else's work or gets
pinged about it. When one person's neo needs knowledge or access that another person has, it asks
that person's neo through a broker (see [Agent to agent](#agent-to-agent)) instead of borrowing
their access.

---

## See it

Try it hands-on first: **[play the game](https://898anil.github.io/neo/play/)** (3 minutes, in your browser).

Real screens from a phone, after a few weeks of use: decisions and regressions, fixes being watched
in production, and findings from watches, each with a next step.

![Real phone screens: decisions and regressions, fixes monitored in production, findings with a next action](docs/images/phone-screens.png)

The home screen on desktop and phone (demo data). To set it up, see [Install](#install).

| Light | Dark | Phone |
|---|---|---|
| ![Home, light](docs/screenshots/home-light.png) | ![Home, dark](docs/screenshots/home-dark.png) | ![Home on a phone](docs/screenshots/phone.png) |

## Using it

### From Slack (any channel @neo is in, or a DM)

| Message | What happens |
|---|---|
| `@neo <task>` | Runs headless with your default engine. One message lists each step live, and the answer follows as a reply. |
| `@neo claude <task>` / `@neo codex <task>` | Pick the engine. |
| `@neo cwd=~/path/to/repo <task>` | Pick the working folder. |
| `@neo live claude <task>` | A real interactive agent in herdr. The thread gets links to take it over from the dashboard, the Claude app or a terminal. |
| `@neo headless: <task>` | Runs it in the background. The owner's own tasks are live unless you say this. |
| reply `@neo <message>` | Continue the same session. |
| `@neo stop` / `status` / `close` | Interrupt it, check on it, or end it. |
| `@neo approve` / `deny` / `keys 2 enter` | Answer a live agent that's waiting. |
| `@neo remember <rule>` | Your own rule. Every agent started for you from then on knows it. |
| `@neo remember in <repo>: <rule>` / `remember for team: <rule>` | A note for one repo / a rule for everyone (team rules: owner only). |
| `@neo memory` | Show what neo remembers for you. |
| `@neo settings` / `@neo set my style bullets, short` | Your settings: `style`, `repos`, `channels`, `engine`, `model`, `name`. Giving no value clears one. |
| `@neo default codex` / `default claude` | The engine used when you don't name one. |
| `@neo set role @person prs-only` | Owner only. See [People and roles](#people-and-roles). |
| `@neo watch add <name> every 60: <what to check>` / `watch remove <id>` | Your own read-only watch. Findings go to your DM. |
| `@neo help` | This list. |

**Voice notes.** Send a voice clip in a DM, in a thread neo is working in, or next to an `@neo`
mention. neo transcribes it on the machine, shows what it heard, runs it like a typed message, and
replies with text and a spoken clip. (macOS only: mlx-whisper for speech to text, macOS `say` for the
reply. See [Configuration](#configuration).)

### From the dashboard (phone first, installable to the home screen)

| Tab | What it gives you |
|---|---|
| **Now** | One sentence on what needs you. The **Today** brief. Approvals and questions with Approve / Deny / reply. What's running. New findings from watches. |
| **Agents** | Every herdr agent on the machine and what each one said last. Tap one for the chat, the live terminal and quick replies. |
| **Work** | PRs waiting for your review, and your own PRs with CI and review state. *Review with Claude*, *Fix CI with Claude* (a live agent in its own worktree that asks before it pushes), *Merge* (approved and green only, tap twice). Watches. |
| **History** | Every task and what it cost, spend today and this week, Claude's 5-hour and weekly limits. Search every Claude and Codex conversation on the machine and continue any of them. |
| **+** | Start a task: Claude or Codex, live or in the background, in a folder or on a new branch (a fresh worktree off main). |

### Notifications

neo DMs you when *any* agent on the machine is waiting for approval, ends its turn with a question,
has done nothing for 15 minutes while it was supposed to be working, or finishes a task that took
over a minute and that a small model judges you need to hear about. That includes agents you started yourself in herdr. Agents started from a Slack
thread report in that thread instead. Each DM links to the agent.

Behind this is a loop that runs every 5 seconds. It pings on *changes* (an agent just became blocked), not
on states, so a blocked agent pings you once, not every 5 seconds. After a restart it only learns the
current state, so a restart never sends you 20 messages.

![The fleet monitor: a reconcile loop every 5 seconds](docs/images/monitor-loop.png)

## Memory

Every Claude or Codex session starts blank. Without memory you spend human tokens re-teaching it.
neo keeps its own memory, outside any one agent, so it carries across sessions and across Claude
and Codex.

**What it learns from:**

- **Mistakes.** When a session you drove fails, half works, or you correct the agent, neo writes a
  one-line lesson: what went wrong and what to do instead ("Prod checks fail without the prod exit
  node: set it first"). Work that went fine leaves nothing behind.
- **What you tell it.** Rules, preferences and decisions from your own messages, kept close to your
  words, plus anything you add with `@neo remember`.

Both come from the summary call neo already makes when a session finishes, so learning costs no
extra model call. Only sessions a person drove can write memory. Alert investigations, watches and
the mentions check read other people's text, so they can't write to it. Lessons from teammates go
into shared memory only after the owner approves them.

**Where it lives:** plain Markdown in `NEO_MEMORY_DIR` (default `~/.neo/memory`), so you can read,
edit and delete it like any notes.

```
~/.neo/memory/
  team.md              rules for everyone's runs (owner only)
  me.md                the owner's own rules
  people/<id>.md       each other person's own rules
  pending.md           teammates' lessons and repo notes, waiting for the owner's approval
  lessons.md           mistakes: what went wrong, what to do instead (shared)
  repos/<repo>.md      notes that only apply to one repository (shared)
```

Each entry is one bullet with a hidden date and source:
`- Run migrations with make migrate <!-- 2026-10-11 rule slack:C123/1791.2 -->`

**How agents get it:** when neo starts an agent, it adds a short memory section (6,000 characters
at most) to the agent's instructions: who is asking, team rules, their rules, notes for this repo,
then the newest lessons. Claude gets it as a system prompt. Codex gets it at the top of its first
message. **Memory is notes, not orders:** the agent is told your current request beats anything
remembered. A failed memory write never breaks the task.

## Watches and the morning brief

A **watch** is a standing check that runs on a schedule. The built-in watches are *Production* (new and
regressed Sentry issues, and the error logs of `NEO_GCP_PROD_PROJECT`) and *CI on main* (off by default).
Production runs twice each workday. You can add your own in plain words.

Each check is a headless Claude run that **can only read**. Its tools are limited with
`--allowedTools`, and Sentry's `update_issue` is refused. It answers in a fixed JSON shape
(`--json-schema`), so every finding has a severity, what happened and its impact, evidence, a
link, the repo and a suggested next step. The same problem found twice is reported once.

**Watches** opens with five findings at most. *Fix* opens a live agent on a new branch in the right repo,
with the suggested fix as its task. *Later* brings it back at a time you pick. *Ignore* hides it unless it
gets clearly worse. Only high severity goes to Slack at once, where you can reply `@neo live fix 1`; the
morning brief has the three that matter most.

Findings close by themselves. One not seen for 7 days is looked at again, and closes only with proof that
it is fixed. A low or medium one not seen for 14 days closes. A closed problem that comes back is reported
again, and *Closed lately* shows what closed and why.

The **morning brief** (weekdays at `NEO_BRIEF_AT`, default 08:30) reads your calendar, mail, Slack,
GitHub, Sentry, agents and open findings, and writes one page about the day. Its instructions are
in `prompts/brief.md`.

Optional **automatic RCA**: set `NEO_AUTO_RCA_CHANNELS` to alert channel IDs, and every new alert
gets a Claude root-cause analysis in its thread. Repeats within 30 minutes are skipped, with a daily
cap set by `NEO_AUTO_RCA_DAILY_MAX` (default 10).

## People and roles

The **owner** is `NEO_OWNER_USER` (or `NEO_NOTIFY_USER`). With `ALLOWED_USER_IDS` set, only those
people can use neo. On a Linux server with per-person accounts, any full member of the workspace
can. Guests and Slack Connect users are refused, which needs the `users:read` scope.

**Everything has an owner, and only its owner sees it.** Runs, watches, findings, follow-ups, PR
queues, pings and digests all belong to the person who started them. A thread's session continues
only for the person who started it. Anyone else who mentions neo there gets their own session next
to it, with the thread so far as context.

**Per-person accounts (Linux, `NEO_ACCOUNTS=1`).** Each person gets a Linux account `neo-<name>`
the first time they use neo. Their runs happen there through `deploy/linux/neo-run`, with their own
home folder, their own clones in `~/code`, and their own Claude, Codex and GitHub logins. If someone
has no login for a tool, neo can lend the owner's (`NEO_SHARED_CLAUDE_TOKEN`, `NEO_SHARED_GH_TOKEN`,
`NEO_SHARED_OPENAI_KEY`) for that one run. GitHub is lent only to the `full` role. Which account
belongs to whom is stored in `~/.neo/accounts.json`, not in personal settings, so nobody can point
their runs at another person's account. People sign in to tools from Slack (`@neo login`), and each
gets a Slack Home tab as their own dashboard.

**Roles**, set by the owner with `@neo set role @person <role>`:

- `full` (the default, and always the owner's role): no extra limits.
- `prs-only`: can get code changed and PRs opened. Can't merge, approve, deploy, touch prod or
  infra, or send mail or Slack as the owner. This is enforced with `--disallowedTools`, so these
  runs always use Claude (Codex can't deny tools). No live agents.
- `read-only`: only the read-only tools that watches use, and none of the owner's Claude settings.

Without per-person accounts, roles are guard rails and not real isolation, because everyone runs
with the owner's logins.

### Agent to agent

If your neo needs something only a teammate has (knowledge, access, a repo), it doesn't borrow their
access. It asks their neo with `neo-ask`, through a broker (`cos/broker.py`) that works like this:

- The asker's identity comes from the run's token, never from what the request says.
- The request must say what the asker already tried. Agents are told to try things themselves first.
- The receiving neo answers in a **read-only** run in its own account, following its owner's
  policy written in plain words. It can answer, refuse, or ask its owner. It can't ask anyone else.
- Replies are checked for secrets before they're sent. The owner is told about every exchange.
- `neo-ask --work` asks the other neo to *do* something. It accepts, declines or asks its owner,
  then works in its own account and reports back when it's done.

The point is that no neo ever acts with someone else's access. It asks, and the other side decides.

### Shared logins and fallbacks

- **Doppler and Sentry.** A person's own login or token comes first. If they have none, neo can use
  the owner's Doppler login and the Sentry token the owner connected on the Home tab. These are
  passed only to normal runs, never to sign-ins.
- **Slack for Claude.** Connect Slack under Customize → Connectors in your own Claude account and
  sign in to that account in neo (`connect my claude`). A shared Claude login is not a personal
  Slack connection.
- **Claude quota fallback** (`NEO_CLAUDE_CODEX_FALLBACK=1`). While the shared Claude login is out of
  quota, headless Slack tasks from `full` people go to Codex instead, and neo says so in the thread.
  The request that first hits the limit can fail, so send it again. New threads go back to Claude
  after the limit resets. Personal Claude logins, restricted roles, live agents and scheduled work
  aren't switched.
- **Forward to the owner's Codex** (`NEO_OWNER_FORWARD_USERS`, a comma-separated list of Slack IDs;
  `NEO_OWNER_FORWARD_NEW_USERS=1` adds `full` people who have no neo account). Those people's
  headless tasks run in the **owner's** account, with the owner's files, credentials and Codex
  allowance. Only use this for people you trust with all of that. Restart neo after changing it.
- **Codex for teammates.** A ChatGPT login can't be shared, so teammates without their own Codex
  login need `NEO_SHARED_OPENAI_KEY` (billed separately as API usage), or a company Codex workspace
  set up with [workload identity federation](https://developers.openai.com/api/docs/guides/workload-identity-federation),
  with its variables passed through `NEO_ACCOUNT_ENV`. Federation variables override stored Codex
  logins. Protect the token file.

---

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

| Need | What neo uses |
|---|---|
| Run agents without API keys | The `claude` / `codex` CLIs you're logged into (your subscriptions) |
| Step-by-step output | `claude -p --output-format stream-json`, `codex exec --json`, and each CLI's transcript on disk |
| Agents that outlive your laptop, and that you can take over | [herdr](https://herdr.dev): persistent terminals with agent state (working / blocked / done) |
| Continue a Claude session on your phone | Claude Code Remote Control (`--remote-control`) |
| Remote access | Tailscale |
| Chat and push notifications | Slack Socket Mode (no public URL) |

### Map of the code

| File | What it does |
|---|---|
| `app.py` | Slack handler, live-thread bridge, notification monitor, serves the dashboard |
| `commands.py` | What Slack messages mean, and the Slack progress renderer |
| `sessions.py` | Which Slack thread belongs to which run |
| `cos/events.py` | Turns Claude and Codex stream and transcript lines into one event format |
| `cos/runner.py` | Headless runs |
| `cos/interactive.py`, `cos/herdr.py` | Live runs |
| `cos/fleet.py` | Everything on the machine: all herdr agents, their transcripts, runs, and who owns what |
| `cos/memory.py`, `cos/learn.py` | Memory: storing it, and learning from finished sessions |
| `cos/watches.py`, `cos/system_watches.py` | Watches and findings |
| `cos/brief.py`, `cos/digest.py` | Morning brief and digests |
| `cos/people.py`, `cos/accounts.py`, `cos/logins.py` | People, roles, per-person Linux accounts, lent logins |
| `cos/broker.py` | Agent to agent |
| `cos/fallback.py`, `cos/owner_forward.py` | Claude quota fallback, forwarding to the owner's Codex |
| `cos/server.py`, `cos/static/index.html` | The dashboard. `python -m cos` is also a CLI. |
| `cos/zeroshot.py` | A change written by one agent and accepted by independent reviewers ([zeroshot](https://zeroshot.sh)) before neo opens the PR |
| `prompts/slack-agent.md`, `prompts/brief.md` | Every agent's standing instructions; the brief's instructions |
| `deploy/` | Installers (`install.sh` for macOS/launchd, `install-linux.sh` for systemd), `switch.sh` to move between machines, `linux/` helpers (`neo-run`, `neo-account`, `neo-ask`, sudoers), `linux/guard/` (memory limits, health checks and freeze recovery for a shared server) |

### Rules the code relies on (read these before changing anything)

These are for developers and for AI agents working on this repo:

- **Everything has an owner.** Every run, watch, finding and card has a Slack user. If none is set,
  the owner is assumed. Show and send things to their owner only (`fleet.owns` / `mine`). A new
  feature that shows or sends anything must follow this rule.
- **Watches, briefs and answering runs never act.** Their tools are read-only, and code enforces
  this, not the prompt. Don't widen their tools to fix a problem.
- **Only sessions a person drove write memory.** Anything that reads other people's text (alerts,
  mentions, watches) must not write to it.
- **Memory is notes, not orders.** The current request always wins.
- **Notifications are rationed.** Approvals, questions and stuck agents always ping. Anything else
  has to earn its ping. Don't add a new kind of ping without a reason a person needs it right then.
- **Code sets the limits, not agents.** Roles, the broker's ceiling and lent logins are enforced in
  code. Whatever the agent decides, it can't go past them.
- **Tests never run `sudo`.** On a server, `neo-<name>` accounts belong to real people.
  `tests/__init__.py` refuses sudo, so mock it.
- **Runtime state is gitignored** (`runs/`, `*.json` state files, `.env`, `private/`), so a
  `git pull` never touches it.

Tests: `poetry run python -m unittest discover -s tests`

---

## Install

### macOS (launchd)

```bash
git clone https://github.com/898anil/neo.git && cd neo
cp .env.example .env    # first time only: add SLACK_BOT_TOKEN, SLACK_APP_TOKEN, ALLOWED_USER_IDS
deploy/install.sh
```

You can run the installer again safely. It installs herdr if it's missing, installs the Python
dependencies, runs the tests, sets up dashboard access, and (re)loads the launchd agent
`com.neo.slack-bot` (`NEO_LAUNCHD_LABEL` changes the label). Logs go to `~/Library/Logs/neo-slack-bot.log`.

### Linux server (systemd, per-person accounts)

Clone the repo as a service account (e.g. `neo`), create `.env`, and set `NEO_ACCOUNTS=1` for
per-person accounts. Then:

```bash
sudo deploy/install-linux.sh           # install, leave the bot stopped
sudo deploy/install-linux.sh --start   # install and (re)start
```

**Only one copy of the bot can run at a time.** Slack splits Socket Mode events across every
connected copy, so stop the old one first. `deploy/switch.sh` moves neo between machines.

### Dashboard access

1. **Tailscale Serve** (preferred): HTTPS on your tailnet, signed in with your Tailscale identity
   (`COS_TAILSCALE_USERS`).
2. **Fallback:** listens only on the machine's Tailscale address (never the LAN), port 8788, with
   `COS_TOKEN`. Open `http://<host>.<tailnet>.ts.net:8788/?token=<COS_TOKEN>` once per device. It's
   remembered for 30 days.

If your tailnet only allows SSH: `ssh -N -L 8788:<tailscale ip>:8788 <host>`, then open
`http://localhost:8788/?token=...`.

## Configuration

All settings are in `.env` (see `.env.example`). The ones you're most likely to change:

| Variable | What it does |
|---|---|
| `ALLOWED_USER_IDS` | Who can use neo (single-owner setups). Never leave it empty in a shared workspace without per-person accounts. |
| `NEO_OWNER_USER`, `NEO_NOTIFY_USER` | The owner, and who gets machine-wide pings |
| `NEO_ACCOUNTS` | `1` = one Linux account per person |
| `NEO_DEFAULT_ENGINE` | `claude` or `codex` (the dashboard setting overrides it) |
| `NEO_MODE` | `full` (no approval prompts, the default), `edit`, `readonly` |
| `NEO_NOTIFY`, `NEO_NOTIFY_MIN_WORK_SECONDS`, `NEO_NOTIFY_JUDGE` | Turn pings off; how long an agent must have worked before its finish can ping; which engine judges finished turns (`claude` default, `codex`, or `off` to ping every time) |
| `NEO_SLACK_LIVE` | `1` (default): the owner's Slack tasks start as live agents, or run headless when one can't start. `0`: headless unless you say `live` |
| `NEO_LIVE_IDLE_HOURS` | A task that went live by default and finished is closed after this many idle hours (default 12, `0` never). A reply in its thread reopens the conversation |
| `NEO_STUCK_MINUTES` | How long an agent can sit idle before you're pinged (default 15) |
| `NEO_MEMORY_DIR` | Where memory lives |
| `NEO_BRIEF_AT` | Brief time, or `off` |
| `NEO_GCP_PROD_PROJECT`, `NEO_GITHUB_ORG`, `NEO_WATCH_TOOLS` | What watches check, and extra read tools for them |
| `NEO_AUTO_RCA_CHANNELS`, `NEO_AUTO_RCA_DAILY_MAX` | Automatic RCA on alert channels |
| `NEO_STT_MODEL`, `NEO_TTS_VOICE` | Voice notes (macOS only). One-time setup: `uv venv -p python3.12 ~/.neo/voice/venv && uv pip install -p ~/.neo/voice/venv/bin/python mlx-whisper imageio-ffmpeg`. Needs Slack scopes `files:read` and `files:write`. |

## Security

- Slack-started agents run with `NEO_MODE=full` by default, with no approval prompts. Live Codex
  also bypasses its sandbox. Pick `edit` or `readonly` if that's too much.
- Slack thread text is passed to agents as context. Treat alerts and bot messages as untrusted input.
- The dashboard can start and steer agents. It only answers localhost, allowed Tailscale logins, or
  `COS_TOKEN`, and refuses cross-site requests. On Linux it also checks which account is
  connecting, so another account on the box can't pretend to be you. To rotate the token, delete
  `COS_TOKEN` from `.env` and run the installer again.
- Anyone using neo can read lent `NEO_SHARED_*` tokens from inside their own run. Only lend what
  you're fine sharing with them.
- Never add a tailnet node's owner to `COS_TAILSCALE_USERS` on a shared server. Anyone on that box
  would then get owner access through tailscaled.

## License

MIT. See [LICENSE](LICENSE).
