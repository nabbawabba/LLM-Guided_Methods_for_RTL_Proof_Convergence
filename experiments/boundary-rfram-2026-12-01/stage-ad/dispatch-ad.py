#!/usr/bin/env python3
"""Stage AD dispatcher (client side). No model call. Launches the built Stage AD finals (one native Jasper call each,
tools/adcall.sh -> Stage AA's t2run.sh -> civ.runner, 8 engine jobs) on the EDA hosts.

Usage (the operator starts it with subprocess.Popen(..., start_new_session=True, stdin=DEVNULL)):
  python3 -B stage-ad/dispatch-ad.py [SET_ID ...] [--group primary|internal] [--repeat] [--retry-invalid] [--dry]
  SET_ID ...        optional subset, in the given order (default: the group's inventory order)
  --group G         primary (default): sets/, tools/adcall.sh, call tags ad-<id>-a<k>, log dispatch-ad.log;
                    internal: the internal-naming group (helpers name rf_ram_if internals), sets-internal/,
                    tools/adicall.sh, call tags adi-<id>-a<k>, log dispatch-adi.log. Groups are never pooled.
  --repeat          repeat pass: a set with exactly one valid attempt gets one more attempt (tag ...-a<k+1>, normally
                    -a2); sets with no valid attempt or already two are skipped. Log gets the suffix -repeat.
  --retry-invalid   first pass: a set whose only attempt(s) ended invalid gets one more (at most 2 in all);
                    repeat pass: an invalid repeat attempt gets one more (at most 4 attempts in all)
  --dry             probe and print what would be launched; launch nothing
Only one Stage AD dispatcher may be live at a time (all stage-ad/state*/dispatcher.pid files are checked).

Launch rule, checked before every launch: shared gate entry count (ls -a $FP/.jasper-run-slots | grep -vc '^\\.')
<= 6; chosen host 1-minute load <= 24; no live Stage AD call on that host; fewer than 3 live Stage AD calls in all;
least-loaded eligible host first. Each call starts on the server in its own session (setsid nohup), so stopping this
dispatcher never stops a call. ssh goes through the keep-alive shim (stage-z/bin first on PATH).
Resumable: a set with a valid result is skipped; a set with a live attempt is tracked, not relaunched.
Log: stage-ad/dispatch-ad.log (one line per launch / end with host, load, gate count); last line contains
'dispatcher finished'."""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AD = FP + "/artifacts/boundary-rfram-20261201/stage-ad"
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
GATE_MAX, LOAD_MAX, MAX_LIVE, POLL, BOUND = 6, 24.0, 3, 30, 10 * 3600
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
_argv = sys.argv[1:]
GROUP = _argv[_argv.index("--group") + 1] if "--group" in _argv else "primary"
if GROUP not in ("primary", "internal"):
    sys.exit("unknown group %s" % GROUP)
args = [a for i, a in enumerate(_argv) if not a.startswith("--") and not (i > 0 and _argv[i - 1] == "--group")]
RETRY = "--retry-invalid" in _argv
DRY = "--dry" in _argv
REPEAT = "--repeat" in _argv
PREFIX = "adi" if GROUP == "internal" else "ad"
CALLSH = "adicall.sh" if GROUP == "internal" else "adcall.sh"
LOG = "stage-ad/dispatch-%s%s.log" % (PREFIX, "-repeat" if REPEAT else "")
STATE = "stage-ad/state-adi" if GROUP == "internal" else "stage-ad/state"
TAGLINE = "[group=%s pass=%s]" % (GROUP, "repeat" if REPEAT else "first")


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
    except Exception as e:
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
    r = ssh(h, "cd /; python3 -I %s/tools/ad_server.py collect --group %s" % (AD, GROUP), timeout=120)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def alive(h, tag):
    o = ssh(h, "pgrep -u $(id -u) -f '[t]2run.sh %s/calls %s ' | wc -l" % (AD, tag)).stdout.strip()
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
        import glob as _g
        for other in _g.glob("stage-ad/state*/dispatcher.pid"):
            try:
                os.kill(int(open(other).read().strip()), 0)
                print("another Stage AD dispatcher is live (%s); refusing" % other, flush=True)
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
        log("cannot read Stage AD collect output; dispatcher finished without launching")
        return 2
    order = [s["set_id"] for s in doc["sets"]]
    unknown = [a for a in args if a not in order]
    if unknown:
        log("unknown set id(s) %s (built sets: %s); dispatcher finished without launching" % (unknown, order))
        return 2
    want = args or order
    by = {s["set_id"]: s for s in doc["sets"]}
    queue, running = [], {}   # running: tag -> (set_id, host, t_launch, misses)
    for sid in want:
        s = by[sid]
        att = s["attempts"]
        live = [c for c in att if c["state"] == "running"]
        nvalid = len([c for c in att if c.get("valid")])
        if REPEAT and not live:
            after = att[[i for i, c in enumerate(att) if c.get("valid")][0] + 1:] if nvalid else []
            if nvalid == 0:
                log("skip %s (no valid first attempt; a repeat needs one)" % sid)
            elif nvalid >= 2:
                log("skip %s (already %d valid attempts)" % (sid, nvalid))
            elif after and not (RETRY and len(att) < 4):
                log("skip %s (repeat attempt %s ended invalid: %s; no retry)" % (sid, after[-1]["tag"],
                                                                                "; ".join(after[-1]["notes"])))
            else:
                queue.append((sid, len(att) + 1))
            continue
        if live:
            parts = live[-1]["started"].split()
            h = parts[1].split(".")[0].lower() if len(parts) > 1 else "eda-1"   # eda-N.EECS.Berkeley.EDU -> eda-N
            running[live[-1]["tag"]] = (sid, h, time.time(), 0)
            log("tracking live %s on %s (started %s)" % (live[-1]["tag"], h, live[-1]["started"]))
        elif s["state"] == "valid":
            log("skip %s (valid result %s, %s)" % (sid, s["result"]["tag"], short(s["result"]["times"])))
        elif att and not (RETRY and len(att) < 2):
            log("skip %s (ended invalid: %s; no retry)" % (sid, "; ".join(att[-1]["notes"])))
        else:
            queue.append((sid, len(att) + 1))
    log(TAGLINE + " dispatcher start pid=%d queue=%s live=%s gate<=%d load<=%.0f max_live=%d one-per-host dry=%s" % (
        os.getpid(), [q[0] for q in queue], list(running), GATE_MAX, LOAD_MAX, MAX_LIVE, DRY))
    t_end = time.time() + BOUND
    ended = []
    while time.time() < t_end and (queue or running):
        # ends
        if running:
            ls = ssh("eda-1", "ls -a %s/calls" % AD).stdout.split()
            for tag in list(running):
                sid, h, t0, miss = running[tag]
                if tag + ".call.json" in ls:
                    d = collect() or {"sets": []}
                    s = next((x for x in d["sets"] if x["set_id"] == sid), None)
                    c = next((a for a in (s or {}).get("attempts", []) if a["tag"] == tag), {})
                    log("ended %s host=%s load=%.2f gate=%d rc=%s valid=%s %s%s" % (
                        tag, h, load(h), gate(h), (c.get("call") or {}).get("runner_rc"), c.get("valid"),
                        short(c.get("times")), "" if c.get("valid") else " notes=%s" % c.get("notes")))
                    ended.append(tag)
                    del running[tag]
                elif time.time() - t0 > 90:
                    a = alive(h, tag)
                    miss = miss + 1 if a == 0 else 0
                    running[tag] = (sid, h, t0, miss)
                    if miss >= 3:
                        log("LOST %s host=%s: started, no call.json, no process in 3 checks; counted as ended "
                            "(invalid), not relaunched" % (tag, h))
                        ended.append(tag)
                        del running[tag]
        launched = False
        if queue and len(running) < MAX_LIVE:
            busy = set(v[1] for v in running.values())
            loads = {h: load(h) for h in HOSTS if h not in busy}
            elig = sorted((l, h) for h, l in loads.items() if l <= LOAD_MAX)
            g = gate(elig[0][1]) if elig else 99
            if elig and g <= GATE_MAX:
                l, h = elig[0]
                sid, k = queue[0]
                tag = "%s-%s-a%d" % (PREFIX, sid, k)
                if DRY:
                    log("DRY would launch %s (%s) on %s load=%.2f gate=%d loads=%s" % (tag, CALLSH, h, l, g, loads))
                    log(TAGLINE + " DRY end (nothing launched)")
                    return 0
                marker = os.path.join(STATE, tag + ".launched")
                try:
                    fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    os.write(fd, ("%s %s\n" % (h, time.strftime("%Y-%m-%dT%H:%M:%S%z"))).encode())
                    os.close(fd)
                except FileExistsError:
                    log("REFUSE %s: local launch marker exists; dropped from queue" % tag)
                    queue.pop(0)
                    continue
                queue.pop(0)
                r = ssh(h, "cd /; setsid nohup bash %s/tools/%s %s %d </dev/null >%s/logs/%s.nohup.log 2>&1 &"
                        % (AD, CALLSH, sid, k, AD, tag))
                log("launch %s on %s load=%.2f gate=%d live_before=%d loads=%s ssh_rc=%s" % (
                    tag, h, l, g, len(running), {k2: round(v, 2) for k2, v in loads.items()}, r.returncode))
                time.sleep(20)
                st = ssh(h, "cat %s/calls/%s.call.started 2>/dev/null" % (AD, tag)).stdout.strip()
                log("confirm %s host=%s alive=%s started=[%s]" % (tag, h, alive(h, tag), st))
                running[tag] = (sid, h, time.time(), 0)
                launched = True
            elif queue:
                if int(time.time()) % 600 < POLL:
                    log("wait queue=%s live=%d gate=%s loads=%s" % (
                        [q[0] for q in queue], len(running), g, {k2: round(v, 2) for k2, v in loads.items()}))
        if not launched:
            if DRY:
                log(TAGLINE + " DRY end: no launch possible now (live=%d of %d, queue=%s); nothing launched" % (
                    len(running), MAX_LIVE, [q[0] for q in queue]))
                return 0
            time.sleep(POLL)
    log(TAGLINE + " dispatcher finished; ended=%s; not launched=%s; still running=%s" % (
        ended, [q[0] for q in queue], list(running)))
    if not DRY:
        try:
            os.remove(pidf)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
