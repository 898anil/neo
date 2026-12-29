#!/usr/bin/python3 -I
"""Watch neo on its server; runs as root (neo-guard.service, installed by install.sh in this folder).

Every 5 seconds:  stop any single process of a neo-<name> account holding more memory than its limit
                  (PROCESS_GB, or less for the names in LIMITS).
Every minute:     check neo's service, dashboard, Slack connection and the disk. neo is restarted when it is running
                  but has failed 3 checks in a row, at most once in 15 minutes and 3 times a day. A restart does not
                  end people's runs (KillMode=process). neo stopped by hand is reported, never started.
Whatever gets stopped, by this, the shared memory limit or earlyoom, is written to /var/lib/neo-notices/<account>, where
neo_notice_hook.py picks it up and tells the run. Problems, fixes and server reboots go to NEO_NOTIFY_USER as a Slack DM, and always to the journal.
"""
import http.client
import json
import os
import pwd
import queue
import re
import signal
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

UNIT = "neo"
ENV_FILE = Path("/home/neo/slack-claude-bot/.env")
STATE_FILE = Path("/var/lib/neo-guard/state.json")
NOTICES = Path("/var/lib/neo-notices")
PROCESS_GB = 16
LIMITS = {"ffmpeg": 10}  # GB; a memory ulimit instead makes ffmpeg hang without a word
HINTS = {"ffmpeg": " Joining several trimmed parts in one filter_complex does this with any long video. Cut each section to its "
                   "own file with -ss/-to before -i, then join them with the concat demuxer, one ffmpeg at a time."}
FAILS = 3
START_GRACE = 180
RESTART_GAP = 15 * 60
RESTARTS_A_DAY = 3
DISK_PERCENT = 90
REPEAT = 6 * 3600  # say again that a problem is still there


def log(text: str) -> None:
    print(text, flush=True)


def sd_notify(text: str) -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if address:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(text.encode(), "\0" + address[1:] if address[0] == "@" else address)


def run(*argv: str) -> str:
    try:
        env = {k: v for k, v in os.environ.items() if k != "NOTIFY_SOCKET"}  # only this process reports to systemd
        return subprocess.run(argv, capture_output=True, text=True, timeout=20, env=env).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def read_env(path: Path) -> dict:
    out = {}
    for line in path.read_text().splitlines():
        key, eq, value = line.partition("=")
        if eq and not key.lstrip().startswith("#"):
            out[key.strip()] = value.strip().strip("\"'")
    return out


# --- runaway processes

def people_processes(proc: Path = Path("/proc")):
    """(pid, start time, account, name, GB of its own memory) for every process of a neo-<name> account."""
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            status = (entry / "status").read_text(errors="replace")
            uid = int(re.search(r"^Uid:\s+(\d+)", status, re.MULTILINE).group(1))
            user = pwd.getpwuid(uid).pw_name
            anon = re.search(r"^RssAnon:\s+(\d+)", status, re.MULTILINE)
            if not user.startswith("neo-") or not anon:
                continue
            start = (entry / "stat").read_text(errors="replace").rpartition(")")[2].split()[19]
            name = re.search(r"^Name:\s+(.*)", status, re.MULTILINE).group(1)
            yield int(entry.name), start, user, name, int(anon.group(1)) / 1048576
        except (OSError, KeyError, AttributeError, IndexError):
            continue  # it ended while we looked


def command_of(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return " ".join(raw.decode(errors="replace").replace("\0", " ").split())[:200]


NOTICE_LOCK = threading.Lock()  # kills are seen by two threads


def notice(account: str, text: str, folder: Path = NOTICES) -> None:
    """Leave word for the account's runs: only it can read the file, and only root can write it."""
    NOTICE_LOCK.acquire()
    try:
        group = pwd.getpwnam(account).pw_gid
        folder.mkdir(exist_ok=True)
        folder.chmod(0o755)
        path = folder / account
        old = path.read_text().splitlines()[-49:] if path.exists() else []
        stamp = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
        temp = folder / f".{account}.tmp"
        temp.write_text("\n".join([*old, json.dumps({"at": time.time(), "text": f"{stamp}: {text}"})]) + "\n")
        os.chown(temp, 0, group)
        temp.chmod(0o640)
        temp.replace(path)
    except (OSError, KeyError) as exc:
        log(f"could not leave a notice for {account}: {exc!r}")
    finally:
        NOTICE_LOCK.release()


KERNEL_KILL = re.compile(r"Memory cgroup out of memory: Killed process (\d+) \((.+?)\).*?anon-rss:(\d+)kB.*?UID:(\d+)")
EARLYOOM_KILL = re.compile(r"sending SIG(?:TERM|KILL) to process (\d+) uid (\d+) \"(.+?)\".*?VmRSS (\d+) MiB")


def parse_kill(line: str):
    """(uid, what to say) when a log line tells of a process stopped for memory by something other than this guard."""
    found = KERNEL_KILL.search(line)
    if found:
        pid, name, kb, uid = found.groups()
        return int(uid), (f"`{name}` (pid {pid}) was killed: neo's runs together reached their shared memory limit and it was "
                          f"the biggest, at {int(kb) / 1048576:.0f} GB.")
    found = EARLYOOM_KILL.search(line)
    if found:
        pid, uid, name, mb = found.groups()
        return int(uid), (f"`{name}` (pid {pid}) was stopped: the server was almost out of memory and it was the biggest, "
                          f"at {int(mb) / 1024:.0f} GB.")
    return None


def follow_kills(out: "queue.Queue") -> None:
    env = {k: v for k, v in os.environ.items() if k != "NOTIFY_SOCKET"}
    while True:
        try:
            with subprocess.Popen(["journalctl", "-f", "-n0", "-o", "cat", "_TRANSPORT=kernel", "+",
                                   "_SYSTEMD_UNIT=earlyoom.service"], stdout=subprocess.PIPE, text=True,
                                  errors="replace", env=env) as proc:
                for line in proc.stdout:
                    kill = parse_kill(line)
                    if not kill:
                        continue
                    try:
                        account = pwd.getpwuid(kill[0]).pw_name
                    except KeyError:
                        continue
                    if account.startswith("neo-"):
                        notice(account, kill[1])
                        out.put(f"On {account}'s account, {kill[1]} I told the run.")
        except OSError as exc:
            log(f"cannot follow the journal: {exc!r}")
        time.sleep(10)


def signal_process(pid: int, start: str, sig: int) -> None:
    """Signal exactly the process that was measured, even if its number was given to a new one since."""
    handle = os.pidfd_open(pid)
    try:
        if Path(f"/proc/{pid}/stat").read_text(errors="replace").rpartition(")")[2].split()[19] == start:
            signal.pidfd_send_signal(handle, sig)
    finally:
        os.close(handle)


def stop_runaways(processes, warned: dict, now: float, kill=signal_process, tell=notice) -> list:
    """SIGTERM what is over the limit, SIGKILL it 10 seconds later. Returns what to tell the owner."""
    said, seen = [], set()
    for pid, start, user, name, gb in processes:
        key, limit = (pid, start), LIMITS.get(name, PROCESS_GB)
        if gb < limit and key not in warned:
            continue
        seen.add(key)
        try:
            if key not in warned:
                warned[key] = now
                tell(user, f"`{name}` (pid {pid}) was stopped: it was using {gb:.0f} GB of memory and its limit is "
                           f"{limit} GB.{HINTS.get(name, '')} Its command: {command_of(pid)}")  # first, so the run finds it at once
                kill(pid, start, signal.SIGTERM)
                said.append(f"Stopped `{name}` on {user}'s account: it was using {gb:.0f} GB of memory "
                            f"(its limit is {limit} GB). neo itself is fine, and I told the run.")
            elif now - warned[key] >= 10:
                kill(pid, start, signal.SIGKILL)
        except (ProcessLookupError, FileNotFoundError):
            pass  # it ended by itself
    for key in set(warned) - seen:
        del warned[key]
    return said


# --- health

def service_state() -> dict:
    out = run("systemctl", "show", UNIT, "-p", "ActiveState,UnitFileState,MainPID,ActiveEnterTimestampMonotonic")
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def dashboard_ok(host: str, port: str) -> bool:
    if host in ("", "0.0.0.0", "::", "localhost"):
        host = "127.0.0.1"
    try:
        with urllib.request.urlopen(f"http://{f'[{host}]' if ':' in host else host}:{port}/login", timeout=10) as answer:
            return answer.status == 200
    except (OSError, ValueError, http.client.HTTPException):
        return False


def slack_connected(pid: str, table: str) -> bool:
    """neo's main process holds an open connection to port 443 outside this machine (Slack's socket)."""
    for line in table.splitlines():
        cells = line.split()
        if f"pid={pid}," in line and len(cells) > 3 and cells[3].endswith(":443") and not cells[3].startswith("127."):
            return True
    return False


def check(env: dict, uptime: float) -> tuple[dict, dict] | None:
    """(problems that a restart may fix, problems that only get reported), each {key: text}. None: too early to tell."""
    fixable, report = {}, {}
    state = service_state()
    active = state.get("ActiveState")
    if not active:
        return None
    if active == "active":
        if uptime - int(state.get("ActiveEnterTimestampMonotonic") or 0) / 1e6 <= START_GRACE:
            return None
        port = env.get("NEO_DASHBOARD_PORT")
        if port and not dashboard_ok(env.get("NEO_DASHBOARD_HOST", ""), port):
            fixable["dashboard"] = "neo's dashboard is not answering"
        table = run("ss", "-Htnp", "state", "established")
        if table and not slack_connected(state.get("MainPID", ""), table):
            fixable["slack"] = "neo is not connected to Slack"
    elif state.get("UnitFileState") == "enabled":  # disabled means neo was moved to another machine
        report["service"] = f"neo's service is {active or 'unknown'}"
    disk = os.statvfs("/")
    used = 100 * (1 - disk.f_bavail / disk.f_blocks)
    if used >= DISK_PERCENT:
        report["disk"] = f"the server's disk is {used:.0f}% full"
    return fixable, report


class Health:
    def __init__(self, state: dict):
        self.state = state
        self.fails: dict[str, int] = {}
        self.told: dict[str, float] = {}

    def step(self, fixable: dict, report: dict, now: float) -> tuple[list, bool]:
        """(messages, restart?) after one round of checks."""
        problems = {**fixable, **report}
        said, restart = [], False
        for key in [k for k in self.fails if k not in problems]:
            del self.fails[key]
            if self.told.pop(key, None):
                said.append(f"Recovered: {key} is fine again.")
        for key in problems:
            self.fails[key] = self.fails.get(key, 0) + 1
        due = [k for k in fixable if self.fails[k] >= FAILS]
        if due:
            recent = [t for t in self.state.get("restarts", []) if now - t < 86400]
            if len(recent) < RESTARTS_A_DAY and (not recent or now - recent[-1] >= RESTART_GAP):
                restart = True
                self.state["restarts"] = recent + [now]
                for key in due:
                    self.told[key] = now
                said.append(f"Restarting neo: {' and '.join(fixable[k] for k in due)}. Work in progress keeps going.")
        for key, text in problems.items():
            if self.fails[key] >= FAILS and now - self.told.get(key, -REPEAT) >= REPEAT:
                self.told[key] = now
                extra = " I've stopped restarting it for now, so it needs a look." if key in fixable else ""
                said.append(f"Problem: {text}.{extra}")
        return said, restart


# --- telling the owner

def send(env: dict, text: str) -> bool:
    token, user = env.get("SLACK_BOT_TOKEN"), env.get("NEO_NOTIFY_USER")
    if not token or not user:
        return True  # nobody to tell; it is in the journal
    request = urllib.request.Request(
        "https://slack.com/api/chat.postMessage",
        data=json.dumps({"channel": user, "text": f":stethoscope: *neo guard* · {text}"}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            result = json.load(answer)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        log(f"could not reach Slack: {type(exc).__name__}")
        return False
    if not result.get("ok"):
        log(f"Slack refused the message: {result.get('error')}")
    return bool(result.get("ok"))


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(mode=0o700, exist_ok=True)
    temp = STATE_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(state))
    temp.replace(STATE_FILE)


def owner_env() -> dict:
    try:
        return read_env(ENV_FILE)
    except OSError:
        return {}


def every(seconds: float, step) -> None:
    """Run step for ever in its own thread, so that a slow network never delays stopping a runaway process."""
    def loop() -> None:
        while True:
            try:
                step()
            except Exception as exc:  # noqa: BLE001 - one bad round must not end the watch
                log(f"{step.__name__} failed: {exc!r}")
            time.sleep(seconds)
    threading.Thread(target=loop, daemon=True, name=step.__name__).start()


def main() -> None:
    state = load_state()
    health, outbox = Health(state), queue.Queue()  # type: Health, queue.Queue
    warned: dict = {}

    def tell_owner(text: str) -> None:
        log(text)
        outbox.put(text)

    def send_messages() -> None:
        while True:
            text = outbox.get()
            while not send(owner_env(), text):
                time.sleep(60)

    def check_health() -> None:
        result = check(owner_env(), time.monotonic())
        if result is None:
            return
        messages, restart = health.step(*result, time.time())
        for text in messages:
            tell_owner(text)
        if restart:
            save_state(state)
            run("systemctl", "try-restart", "--no-block", UNIT)  # not one that was stopped by hand meanwhile

    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if state.get("boot") not in (None, boot):
        tell_owner("The server restarted. If nobody did that on purpose, it probably froze and recovered by itself. "
                   "Tasks that were running need to be continued by hand.")
        for account in (p.pw_name for p in pwd.getpwall() if p.pw_name.startswith("neo-")):
            notice(account, "The server restarted, possibly after freezing for lack of memory. Commands and background jobs "
                            "that were running then were cut off, so files they were writing may be incomplete.")
    state["boot"] = boot
    try:
        save_state(state)
    except OSError as exc:
        log(f"could not save the state: {exc!r}")
    kills: queue.Queue = queue.Queue()
    threading.Thread(target=follow_kills, args=(kills,), daemon=True).start()
    every(60, check_health)
    every(60, send_messages)
    sd_notify("READY=1")
    while True:
        for text in stop_runaways(people_processes(), warned, time.monotonic()):
            tell_owner(text)
        while not kills.empty():
            tell_owner(kills.get())
        sd_notify("WATCHDOG=1")
        time.sleep(5)


if __name__ == "__main__":
    main()
