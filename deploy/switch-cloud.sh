#!/usr/bin/env bash
# Move the live neo between spark and the neo-dev VM (GCP anyteam-infrie-dev), from the laptop.
#
#   deploy/switch-cloud.sh status       which one is running
#   deploy/switch-cloud.sh sync-creds   refresh the people's and neo's logins on neo-dev (spark keeps running)
#   deploy/switch-cloud.sh to-cloud     stop neo on spark, copy fresh logins and state, start it on neo-dev
#   NEO_CARRY=1 ... to-cloud            don't wait for running tasks: stop them, and carry them on on neo-dev
#   deploy/switch-cloud.sh to-spark     stop neo on neo-dev, start spark again (state made on neo-dev stays there)
#
# Only one copy may run: Slack splits Socket Mode events across every connected copy.
# neo-dev pulls from spark over Tailscale with its own key (root's ~/.ssh/neo_migrate, accepted on spark only
# from neo-dev's tailnet address). Logins are copied again at cutover because Claude and Codex rotate their
# refresh tokens: copies taken earlier go stale while spark keeps using them.
#
# Never run claude or codex in a person's account on neo-dev (not even `claude auth status`) while spark is
# live: a refresh on one machine spends the refresh token the other still holds, and the next refresh there
# fails and signs that person out on both. sync-creds only copies files; it never runs the CLIs.
set -euo pipefail

SPARK=${NEO_SPARK_HOST:-spark}
SPARK_TS=${NEO_SPARK_TS:-100.119.4.119}
VM=${NEO_VM:-neo-dev}
HTTPS_PORT=8443
DASH_PORT=8788
# Slack id -> account; only these people move.
PEOPLE="U0ABVSG4ZPX:neo-anil U032PETH11C:neo-ajay U055WEGBFEE:neo-yosh U0CC2G18RJR:neo-bryant"

say() { printf '==> %s\n' "$*"; }
if [ "${NEO_ON_VM:-0}" = 1 ]; then  # run as root on neo-dev itself: a laptop dropping off can't strand the switch
  vm() { bash -c "$1" </dev/null; }
  vm_root_script() { env SPARK_TS="$SPARK_TS" PEOPLE="$PEOPLE" bash -s -- "$1"; }
  spark() { ssh -n -i /root/.ssh/neo_migrate -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 "anil@$SPARK_TS" "$1"; }
else
  vm() { ssh -n -o BatchMode=yes -o ConnectTimeout=20 "$VM" "$1"; }
  vm_root_script() { ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 "$VM" \
           "sudo -n env SPARK_TS=$SPARK_TS PEOPLE='$PEOPLE' bash -s -- $1"; }
  spark() { ssh -n -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 "$SPARK" "$1"; }
fi
spark_retry() { local _; for _ in 1 2 3 4 5 6; do spark "$1" && return 0; sleep 5; done; return 1; }  # idempotent commands only

spark_running() { spark "systemctl is-active --quiet neo"; }
vm_running() { [ "$(vm 'systemctl is-active neo' || true)" = active ]; }

# Runs on neo-dev as root. $1: "creds" (logins only) or "all" (logins and neo's state).
PULL=$(cat <<'EOS'
set -euo pipefail
WHAT=$1
# -n: this script arrives on stdin; an ssh without it would swallow the rest of it
SSH="ssh -n -i /root/.ssh/neo_migrate -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 anil@$SPARK_TS"
pull() {  # $1: shell run as root on spark writing a tar.gz to stdout; $2: where to unpack
  for i in 1 2 3 4 5; do
    if $SSH "sudo -n bash -c $(printf %q "$1")" > /root/pull.tgz && tar -tzf /root/pull.tgz >/dev/null 2>&1; then
      chmod 600 /root/pull.tgz; tar --numeric-owner --same-owner -xpzf /root/pull.tgz -C "$2"; rm -f /root/pull.tgz; return 0
    fi
    echo "  retry $i"; sleep 5
  done
  rm -f /root/pull.tgz; echo "  FAILED"; return 1
}
CREDS=".claude/.credentials.json .claude.json .claude/settings.json .codex/auth.json .codex/config.toml .config/gh .config/gcloud .doppler .gitconfig .ssh"
GCLOUD_SKIP="--exclude=*/.config/gcloud/logs --exclude=*/.config/gcloud/cache --exclude=*/.config/gcloud/virtenv --exclude=*/.config/gcloud/surface_data"
ACCOUNTS=""; IDS=""
for p in $PEOPLE; do ACCOUNTS="$ACCOUNTS ${p#*:}"; IDS="$IDS ${p%%:*}"; done
echo "  logins: neo $ACCOUNTS"
pull "cd /home && for u in neo $ACCOUNTS; do for p in $CREDS; do [ -e \$u/\$p ] && echo \$u/\$p; done; done | tar --numeric-owner $GCLOUD_SKIP -czf - -T -" /home
for u in neo $ACCOUNTS; do  # folders tar made on the way down belong to the person, not root
  find /home/$u -mindepth 1 -maxdepth 1 -user root -type d -exec chown $u:$u {} + -exec chmod 700 {} +
done
[ "$WHAT" = all ] || exit 0
echo "  conversations and runs changed since the last copy"
[ -x /root/work.sh ] && { bash /root/work.sh quick </dev/null | grep -v 'vanished' || true; }
[ -x /root/seed.sh ] && { bash /root/seed.sh </dev/null | grep -v 'rc=0' || true; }
echo "  neo's state"
STATE="auto_rca.json cards.json chief.json findings.json loops.json mentions.json seen.json sessions.json settings.json titles.json urgent.json usage.json shared-claude-usage.json watches.json broker.json personal.json onboarding.json undo.json sign_in_threads.json tokens.json nudged.json dm_channels.json slack_sign_ins.json dash_sessions.json dash_used.json digests a2a-files resume.json"
pull "cd /home/neo/slack-claude-bot && ls -d $STATE 2>/dev/null | tar --numeric-owner -czf - -T -" /home/neo/slack-claude-bot
pull "cd /home/neo && tar --numeric-owner --exclude=.neo/logs --exclude=.neo/zeroshot --exclude=.neo/people --exclude=.neo/accounts.json -czf - .neo" /home/neo
pull "cd /home/neo && tar --numeric-owner -czf - .neo/accounts.json $(for id in $IDS; do [ -n "$id" ] && printf '.neo/people/%s.json ' $id; done)" /home/neo
python3 - "$IDS" <<'EOP'
import json, sys
keep = set(sys.argv[1].split())
path = "/home/neo/.neo/accounts.json"
data = json.load(open(path))
json.dump({k: v for k, v in data.items() if k in keep}, open(path, "w"), indent=1)
print("  accounts:", sorted(data[k] for k in data if k in keep))
EOP
chown -R neo:neo /home/neo/slack-claude-bot /home/neo/.neo
EOS
)

# Runs on neo-dev as root: publish the dashboard like install-linux.sh does, then start neo.
START=$(cat <<EOS
set -euo pipefail
cd /home/neo/slack-claude-bot
DNS=\$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
timeout 20 tailscale funnel --bg --https=$HTTPS_PORT http://127.0.0.1:$DASH_PORT >/dev/null 2>&1 || true
if tailscale funnel status 2>/dev/null | grep -q 'Funnel on'; then
  echo "  dashboard: https://\$DNS:$HTTPS_PORT (public, Funnel)"
else
  timeout 20 tailscale serve --bg --https=$HTTPS_PORT http://127.0.0.1:$DASH_PORT >/dev/null 2>&1 || true
  tailscale serve status 2>/dev/null | grep -q ":$HTTPS_PORT" \
    && echo "  dashboard: https://\$DNS:$HTTPS_PORT (tailnet only: Funnel is not allowed for this device yet)" \
    || echo "  WARNING: dashboard unpublished"
fi
grep -vE '^(NEO_DASHBOARD_URL|NEO_DASHBOARD_HOST)=' .env > .env.tmp && cat .env.tmp > .env && rm .env.tmp
echo "NEO_DASHBOARD_URL=https://\$DNS:$HTTPS_PORT" >> .env
systemctl enable -q neo
systemctl restart neo
sleep 8
systemctl is-active -q neo && echo "  neo running" || { echo "  neo NOT running:"; tail -20 /home/neo/.neo/logs/neo-slack-bot.log; exit 1; }
grep "Starting Neo bot" /home/neo/.neo/logs/neo-slack-bot.log | tail -1 || true
EOS
)

# A reply still being written when neo stops never reaches Slack, so this gives up instead of cutting one off.
wait_for_spark_runs() {
  local mins=${NEO_WAIT_MINUTES:-30} busy=""
  say "waiting for runs in progress on spark (up to $mins min)"
  for _ in $(seq $((mins * 4))); do
    busy=$(spark "sudo -n python3 - <<'EOF'
import glob, json, os
for p in sorted(glob.glob('/home/neo/slack-claude-bot/runs/*/meta.json'))[-300:]:
    try:
        m = json.load(open(p))
    except Exception:
        continue
    pid = m.get('pid')
    if m.get('runtime') != 'herdr' and (m.get('status') in ('queued', 'running')
                                        or (pid and os.path.exists(f'/proc/{pid}/cmdline')
                                            and b'neo-run' in open(f'/proc/{pid}/cmdline', 'rb').read())):
        print(m['id'], m.get('account'), m.get('source'), end='; ')
EOF") || busy="spark unreachable"
    [ -z "$busy" ] && return 0
    sleep 15
  done
  echo "    still running: $busy"; say "nothing changed; run it again later"; return 1
}

# Runs on spark as root once neo is stopped there (its engines live on): ends each run's engine by its own pid, checked to
# be that run's, and writes resume.json for app.resume_moved() to carry them on. neo-run ends the whole process group.
CARRY=$(cat <<'EOS'
import glob, json, os, pwd, signal, time
BASE = "/home/neo/slack-claude-bot"
NOTE = ("Neo has moved to a new machine (neo-dev: Ubuntu 24.04, arm64, 8 cores) and you were stopped partway through this. Carry on from "
        "where you left off; don't redo what is finished. Your home folder has the same path and the files this task used were copied over, "
        "as were ffmpeg, Chrome, fonts and your own tools, but background jobs you had started are gone and a file being written at "
        "that moment may be incomplete. Other folders under ~/code may not have come along: clone repositories again if you need them. "
        "Check what is there first. If something you need exists only on the old machine, name it exactly instead of making it up.")
def save(path, data, like):
    st = os.stat(like); tmp = path + ".carry"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
        json.dump(data, fh, indent=1)
    os.chown(tmp, st.st_uid, st.st_gid); os.replace(tmp, path)
def engine(pid):
    try:
        return pid and b"neo-run\0--spec-fd" in open(f"/proc/{pid}/cmdline", "rb").read()
    except OSError:
        return False
rows, broker = [], json.load(open(BASE + "/broker.json"))
for path in sorted(glob.glob(BASE + "/runs/*/meta.json"))[-300:]:
    m = json.load(open(path)); pid = m.get("pid")
    if m.get("runtime") == "herdr" or m.get("status") not in ("queued", "running"):
        continue
    if engine(pid):
        os.kill(pid, signal.SIGTERM)
        for _ in range(80):
            if not engine(pid): break
            time.sleep(0.25)
    ended = not engine(pid)
    m = json.load(open(path)); m.update(status="cancelled", pid=None)
    task = broker.get("tasks", {}).get(m.get("a2a_task") or "")
    what = "dropped"
    if task and task.get("status") == "working":
        raw = os.path.dirname(path) + "/raw.jsonl"
        reports = [json.loads(l).get("result") or "" for l in open(raw, errors="replace") if '"type":"result"' in l]
        if any(len(r) > 1000 for r in reports) and time.time() - os.path.getmtime(raw) > 900:
            m["status"], what = "done", "already reported: its result is delivered after the move"
        elif m.get("session_id"):
            task["resuming"], what = True, "carries on"
            rows.append({"task": task["id"], "prompt": NOTE})
    elif m.get("source") == "slack" and m.get("slack_channel") and m.get("slack_thread") and m.get("session_id"):
        what = "carries on"
        rows.append({"channel": m["slack_channel"], "thread": m["slack_thread"], "user": m.get("slack_user"), "prompt": NOTE})
    save(path, m, path)
    print("  ", m["id"], m.get("account"), m.get("source"), "stopped" if ended else "STILL RUNNING", "|", what)
broker["inflight"] = {}
save(BASE + "/broker.json", broker, BASE + "/broker.json"); save(BASE + "/resume.json", rows, BASE + "/broker.json")
EOS
)

case "${1:-status}" in
  status)
    spark_running && echo "spark: running" || echo "spark: stopped"
    vm_running && echo "$VM: running" || echo "$VM: stopped"
    ;;
  sync-creds)
    say "refreshing logins on $VM from spark"
    vm_root_script creds <<<"$PULL"
    ;;
  to-cloud)
    vm_running && { say "neo already runs on $VM"; exit 0; }
    [ "${NEO_CARRY:-0}" = 1 ] || wait_for_spark_runs
    say "stopping neo on spark"
    spark_retry "sudo -n systemctl disable --now neo && ! systemctl is-active -q neo" \
      || { say "could not confirm spark stopped: starting it again"; spark_retry "sudo -n systemctl enable --now neo"; exit 1; }
    if [ "${NEO_CARRY:-0}" = 1 ]; then
      say "stopping the tasks still running, to carry them on on $VM"
      spark "echo $(printf %s "$CARRY" | base64 | tr -d '\n') | base64 -d | sudo -n python3 -I -" \
        || { say "could not stop them cleanly: starting spark again"; spark_retry "sudo -n systemctl enable --now neo"; exit 1; }
    fi
    say "copying fresh logins and state to $VM"
    if ! vm_root_script all <<<"$PULL"; then
      say "copy failed: starting spark again"; vm "sudo systemctl disable --now neo" || true; spark_retry "sudo -n systemctl enable --now neo"; exit 1
    fi
    say "starting neo on $VM"
    if ! vm_root_script "" <<<"$START"; then
      say "$VM did not start: starting spark again"; vm "sudo systemctl disable --now neo" || true; spark_retry "sudo -n systemctl enable --now neo"; exit 1
    fi
    spark "sudo -n tailscale funnel --https=$HTTPS_PORT off" >/dev/null 2>&1 || true
    say "neo runs on $VM; spark's bot is stopped and disabled (its other services are untouched)"
    ;;
  to-spark)
    say "stopping neo on $VM"
    vm "sudo systemctl disable --now neo; sudo tailscale funnel --https=$HTTPS_PORT off >/dev/null 2>&1 || true"
    say "starting neo on spark"
    spark "sudo -n tailscale funnel --bg --https=$HTTPS_PORT http://127.0.0.1:$DASH_PORT >/dev/null; sudo -n systemctl enable --now neo; systemctl is-active neo"
    ;;
  *) echo "usage: $0 status|sync-creds|to-cloud|to-spark"; exit 2 ;;
esac
