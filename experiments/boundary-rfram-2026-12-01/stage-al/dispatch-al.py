#!/usr/bin/env python3
"""Stage AL dispatcher (client side; no model call). Launches the ten ablation runs A0..A9 (stage-al/PROTOCOL.md), each
as `setsid nohup bash $AL/tools/alcall.sh <id>` detached on the chosen server (its own session, stdin /dev/null), so
neither this process nor its ssh holds the run. Rule: at most 2 Stage AL runs live; launch only when the shared gate
holds fewer than 8 slots and the chosen host's 1-minute load is <= 24; host = least loaded of eda-1..4 (+8 per own
live run). Resumable: a run whose $AL/calls/<tag>.call.started exists is never relaunched. Log stage-al/dispatch-al.log.

  python3 -B stage-al/dispatch-al.py --all [--dry]
  python3 -B stage-al/dispatch-al.py            (no argument: prints this help, launches nothing)
"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AL = FP + "/artifacts/boundary-rfram-20261201/stage-al"
ORDER = ["A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9"]
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
GATE_LT, LOAD_MAX, MAX_LIVE, POLL, BOUND = 8, 24.0, 2, 20, 3 * 3600
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
LOG = os.path.join(ROOT, "stage-al", "dispatch-al.log")
DRY = False


def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%S%z") + " " + m
    if not DRY:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    print(line, flush=True)


def ssh(h, cmd, timeout=60):
    try:
        return subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", h, cmd], env=ENV,
                              capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL).stdout.strip()
    except Exception:
        return ""


def gate():
    for h in HOSTS:
        o = ssh(h, "ls -a %s/.jasper-run-slots | grep -vc '^\\.'" % FP)
        if o.isdigit():
            return int(o)
    return 99


def load(h):
    try:
        return float(ssh(h, "cut -d' ' -f1 /proc/loadavg"))
    except ValueError:
        return 999.0


def status(h):
    """{id: 'queued'|'running'|'ended'} from the server call files."""
    o = ssh(h, "cd %s/calls 2>/dev/null && ls" % AL)
    names = set(o.split())
    out = {}
    for r in ORDER:
        t = "al-bge7-%s" % r
        out[r] = "ended" if t + ".call.json" in names else "running" if t + ".call.started" in names else "queued"
    return out


def main(argv=None):
    global DRY
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help") or "--all" not in argv:
        print(__doc__)
        return 0
    DRY = "--dry" in argv
    t_end, live, tried = time.time() + BOUND, {}, set()
    st = status("eda-3")
    log("start status=%s dry=%s" % (st, DRY))
    while time.time() < t_end:
        st = status("eda-3")
        for r in list(live):
            if st[r] == "ended":
                log("ended %s on %s" % (r, live.pop(r)))
            elif st[r] == "queued":
                log("REFUSED %s on %s: no call.started after launch (see $AL/logs/%s.call.out); not retried"
                    % (r, live.pop(r), r))
        for r in [x for x in ORDER if st[x] == "running" and x not in live]:
            live[r] = "?"
        todo = [r for r in ORDER if st[r] == "queued" and r not in tried]
        if not todo and not live:
            break
        if todo and len(live) < MAX_LIVE:
            g = gate()
            ld = {h: load(h) for h in HOSTS}
            eff = {h: ld[h] + 8 * sum(1 for v in live.values() if v == h) for h in HOSTS}
            h = min(HOSTS, key=eff.get)
            ok = g < GATE_LT and ld[h] <= LOAD_MAX
            if DRY:
                log("dry: next=%s host=%s gate=%s loads=%s -> %s" % (todo[0], h, g, ld, "would launch" if ok else "would wait"))
                log("dispatcher finished (dry run: nothing launched)")
                return 0
            if ok:
                r = todo[0]
                ssh(h, "mkdir -p %s/logs && cd / && setsid nohup bash %s/tools/alcall.sh %s </dev/null >%s/logs/%s.call.out "
                       "2>&1 &" % (AL, AL, r, AL, r), timeout=60)
                live[r] = h
                tried.add(r)
                log("launched %s on %s gate=%s load=%s" % (r, h, g, ld[h]))
                time.sleep(15)
                continue
            log("waiting: gate=%s loads=%s" % (g, ld))
        time.sleep(POLL)
    log("dispatcher finished; status=%s" % status("eda-3"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
