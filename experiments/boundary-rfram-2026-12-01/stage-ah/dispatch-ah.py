#!/usr/bin/env python3
"""Stage AH dispatcher (client side). No model call. Launches the built Stage AH finals (P4, P5: connected design +
helpers + contract assumptions; one native Jasper call each through tools/ahcall.sh -> Stage AA t2run.sh ->
civ.runner, 8 engine jobs, plus the Stage T4 jg.log sidecar) on the EDA hosts.

Usage (start detached: subprocess.Popen(..., start_new_session=True, stdin=DEVNULL)):
  python3 -B stage-ah/dispatch-ah.py [--dry] [--retry-invalid]
Launch rule, checked before every launch:
  - fewer than 3 live Stage AH calls in all;
  - the shared gate holds fewer than 8 slots (ls -a $FP/.jasper-run-slots | grep -vc '^\\.'), else wait (yield);
  - the chosen host's 1-minute load is <= 24; host = least effective load (load + 8 x own live calls there).
Each call starts in its own server session (setsid nohup, stdin /dev/null); stopping this dispatcher never stops
a call. Resumable: a tag with call.started on the server is tracked or skipped, never relaunched (a technically
invalid call is repeated once only with --retry-invalid, under tag <tag>-r2 -- not implemented as automatic).
Log: stage-ah/dispatch-ah.log (host, load, gate count per launch and end); last line 'dispatcher finished'."""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AH = FP + "/artifacts/boundary-rfram-20261201/stage-ah"
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
GATE_LT, LOAD_MAX, MAX_LIVE, POLL, BOUND = 8, 24.0, 3, 30, 8 * 3600
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
DRY = "--dry" in sys.argv
CONTROL = "--control" in sys.argv   # load-control pass: stored P1 scripts (control/<id>/plan.json)
LOG = "stage-ah/dispatch-ah-control.log" if CONTROL else "stage-ah/dispatch-ah.log"
STATE = "stage-ah/state-control" if CONTROL else "stage-ah/state"


def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%S%z") + " " + m
    if not DRY:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    print(line, flush=True)


def ssh(h, cmd, timeout=40):
    try:
        return subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", h, cmd],
                              capture_output=True, text=True, timeout=timeout, env=ENV, stdin=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001
        return subprocess.CompletedProcess([], 255, "", str(e))


def gate(h):
    o = ssh(h, "ls -a %s/.jasper-run-slots | grep -vc '^\\.'" % FP).stdout.strip()
    return int(o) if o.isdigit() else 99


def load(h):
    try:
        return float(ssh(h, "cut -d' ' -f1 /proc/loadavg").stdout.strip())
    except ValueError:
        return 999.0


def collect(h="eda-1"):
    r = ssh(h, "cd /; python3 -I %s/tools/ah_server.py %s" % (AH, "collect-control" if CONTROL else "collect"), timeout=180)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def alive(h, tag):
    o = ssh(h, "pgrep -u $(id -u) -f '[t]2run.sh %s/calls %s ' | wc -l" % (AH, tag)).stdout.strip()
    return int(o) if o.isdigit() else -1


def short(times):
    out = []
    for o in ("RD", "PC"):
        v = (times or {}).get(o) or {}
        out.append("%s=%s%s" % (o, v.get("status", "pending"), "@%ss" % v["s"] if v.get("s") is not None else ""))
    return " ".join(out)


def main():
    os.makedirs(STATE, exist_ok=True)
    pidf = os.path.join(STATE, "dispatcher.pid")
    if not DRY:
        if os.path.exists(pidf):
            try:
                os.kill(int(open(pidf).read().strip()), 0)
                print("another Stage AH dispatcher is live; refusing", flush=True)
                return 3
            except (OSError, ValueError):
                pass
        open(pidf, "w").write(str(os.getpid()))
    doc = None
    for _ in range(5):
        doc = collect()
        if doc:
            break
        time.sleep(20)
    if not doc:
        log("cannot read Stage AH collect output; dispatcher finished without launching")
        return 2
    queue, running = [], {}
    for c in doc["calls"]:
        tag = c["tag"]
        if c["state"] == "running":
            h = c["started"].split()[1].split(".")[0].lower()
            running[tag] = (c, h, time.time(), 0)
            log("tracking live %s on %s" % (tag, h))
        elif c["state"] == "ended":
            log("skip %s (ended valid=%s %s)" % (tag, c["valid"], short(c.get("times"))))
        elif os.path.exists(os.path.join(STATE, tag + ".launched")):
            log("skip %s (local launch marker exists, no call.started on server)" % tag)
        else:
            queue.append(c)
    log("dispatcher start pid=%d queue=%d %s live=%s gate<%d load<=%.0f max_live=%d dry=%s" % (
        os.getpid(), len(queue), [q["tag"] for q in queue], list(running), GATE_LT, LOAD_MAX, MAX_LIVE, DRY))
    t_end = time.time() + BOUND
    ended = []
    last_wait = 0
    while time.time() < t_end and (queue or running):
        if running:
            ls = ssh("eda-1", "ls -a %s/calls" % AH).stdout.split()
            for tag in list(running):
                c0, h, t0, miss = running[tag]
                if tag + ".call.json" in ls:
                    d = collect() or {"calls": []}
                    c = next((x for x in d["calls"] if x["tag"] == tag), {})
                    log("ended %s host=%s load=%.2f gate=%d rc=%s valid=%s %s%s" % (
                        tag, h, load(h), gate(h), (c.get("call") or {}).get("runner_rc"), c.get("valid"),
                        short(c.get("times")), "" if c.get("valid") else " notes=%s" % c.get("notes")))
                    ended.append(tag)
                    del running[tag]
                elif time.time() - t0 > 90:
                    a = alive(h, tag)
                    miss = miss + 1 if a == 0 else 0
                    running[tag] = (c0, h, t0, miss)
                    if miss >= 3:
                        log("LOST %s host=%s: no call.json, no process in 3 checks; counted as ended (invalid), "
                            "not relaunched" % (tag, h))
                        ended.append(tag)
                        del running[tag]
        launched = False
        if queue and len(running) < MAX_LIVE:
            own = {}
            for v in running.values():
                own[v[1]] = own.get(v[1], 0) + 1
            loads = {h: load(h) for h in HOSTS}
            elig = sorted((l + 8 * own.get(h, 0), l, h) for h, l in loads.items() if l <= LOAD_MAX)
            g = gate(elig[0][2]) if elig else 99
            if elig and g < GATE_LT:
                _, l, h = elig[0]
                c = queue[0]
                tag = c["tag"]
                plan = ("%s/control/%s/plan.json" % (AH, c["set_id"]) if CONTROL
                        else "%s/sets/%s/%s/plan.json" % (AH, c["set_id"], c["pos"]))
                if DRY:
                    log("DRY would launch %s on %s load=%.2f gate=%d loads=%s" % (tag, h, l, g, loads))
                    return 0
                marker = os.path.join(STATE, tag + ".launched")
                try:
                    fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    os.write(fd, ("%s %s\n" % (h, time.strftime("%Y-%m-%dT%H:%M:%S%z"))).encode())
                    os.close(fd)
                except FileExistsError:
                    log("REFUSE %s: local launch marker exists; dropped" % tag)
                    queue.pop(0)
                    continue
                queue.pop(0)
                r = ssh(h, "cd /; setsid nohup bash %s/tools/ahcall.sh %s </dev/null >%s/logs/%s.nohup.log 2>&1 &"
                        % (AH, plan, AH, tag))
                log("launch %s on %s load=%.2f gate=%d live_before=%d loads=%s ssh_rc=%s" % (
                    tag, h, l, g, len(running), {k: round(v, 2) for k, v in loads.items()}, r.returncode))
                time.sleep(20)
                st = ssh(h, "cat %s/calls/%s.launch.txt 2>/dev/null" % (AH, tag)).stdout.strip()
                log("confirm %s host=%s alive=%s launch=[%s]" % (tag, h, alive(h, tag), st))
                running[tag] = (c, h, time.time(), 0)
                launched = True
            elif time.time() - last_wait > 600:
                last_wait = time.time()
                log("wait (yield) queue=%d live=%d gate=%s loads=%s" % (
                    len(queue), len(running), g, {k: round(v, 2) for k, v in loads.items()}))
        if not launched:
            time.sleep(POLL)
    log("dispatcher finished; ended=%s; not launched=%s; still running=%s" % (
        ended, [q["tag"] for q in queue], list(running)))
    try:
        os.remove(pidf)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
