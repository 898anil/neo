# Failsafes for neo's server

One person's runaway job should not take neo down for everyone. `sudo deploy/linux/guard/install.sh` sets this up
on a systemd server, and is safe to run again. It does not restart neo.

| Layer | What it does |
|---|---|
| `memory.conf` | neo's runs share a memory limit (38 GB for `neo`, 10 GB for `neo-herdr`); only the runaway process is killed |
| `earlyoom` | stops the biggest process when the server itself is almost out of memory |
| `neo_guard.py` | stops any process of a `neo-<name>` account over 16 GB (`ffmpeg`: 10 GB); every minute checks neo's service, dashboard, Slack connection and the disk, restarts neo when it hangs, and sends `NEO_NOTIFY_USER` a DM |
| `neo_notice_hook.py` | a Claude Code hook that tells the run what was stopped and why, so it changes its method |
| `neo-softdog.service`, `watchdog.conf` | the kernel reboots the server when it has been frozen for 2 minutes |

The limits suit a server with 62 GB of memory: change them in `install.sh` and at the top of `neo_guard.py`.
The hook goes in `/etc/claude-code/managed-settings.json`, so it is loaded by every Claude Code on the server; it does
nothing outside `neo-<name>` accounts. Codex runs are protected too, but are not told why something was stopped.

## Worth adding outside the server

Nothing on the server can report that the server is gone.

- **An alert** when it stops sending network traffic, or sends almost none, for 10 minutes. Measure a normal quiet
  period first: a frozen server still sends a few bytes a second.
- **Daily disk snapshots**, kept for two weeks. They hold everyone's logins, so limit who can read them. Never start neo
  on a restored copy while the live one runs: both would answer in Slack.

## A team rule for heavy jobs

Limits stop a bad job; this keeps runs from starting one. Put it in neo's `memory/team.md`:

> HEAVY JOBS. This server is shared. Run one ffmpeg or other heavy job at a time. Never cut long video with several trim
> filters on one input plus concat in one filter_complex: it holds unpacked frames in memory. For a few sections, open the
> file once per section (`-ss START -t LENGTH -i in.mp4`) and concat those inputs. For many, cut each to its own file and
> join them with the concat demuxer and `-c copy`. Always cut from the original, compress only once, and check the lengths
> of the video and audio before using the result. If a job is killed for memory, change the method; do not repeat it.
