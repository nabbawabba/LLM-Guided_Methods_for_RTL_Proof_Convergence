#!/usr/bin/env python3
"""Client-side launcher for Stage P (BH versus real-time M2-con). Launch orchestration only: the
stage tools run unchanged, every cell in its own session, so stopping this process never stops
a cell. A case-draw is sized as two sessions; the wave size follows the sessions committed to
Stage O (live ro_local drivers) and the reserve in stage-p/reserve.txt (Stage N and probes)."""
import json, os, subprocess, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
LOG = "stage-p/dispatch.log"
BOUND = 8 * 3600
CASES = ["sw", "add", "xori", "srai", "jalr", "bge"]
# v2: sw-1, add-1, xori-1 were launched by dispatch-v1.py with the v1 waiter; the rest use the fixed waiter rp_m2c2.py.
queue = [("srai", 1), ("jalr", 1), ("bge", 1)] + [(c, 2) for c in CASES] + [("sw", 3), ("add", 3), ("xori", 3)]
tries = {}
live = {}     # (case, d) -> dict(g=Popen, c=Popen, m=Popen, A=host, B=host)
post = []

def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + m
    open(LOG, "a").write(line + "\n"); print(line, flush=True)

def sh(cmd, out=None):
    if out:
        with open(out, "w") as f:
            return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
    return subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)

def load(h):
    try:
        o = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", h, "cut -d' ' -f1 /proc/loadavg"],
                           capture_output=True, text=True, timeout=25).stdout.strip()
        return float(o)
    except Exception:
        return 999.0

def o_alive():
    r = sh(["pgrep", "-f", "ro_local.py run"])
    return len([x for x in r.stdout.split() if x.strip()])

def g_alive():
    r = sh(["pgrep", "-f", "sp.py run --root"])
    return len([x for x in r.stdout.split() if x.strip()])

def reserve():
    try: return int(open("stage-p/reserve.txt").read().strip())
    except Exception: return 3

def spawn(logname, cmd):
    return subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                            stdout=open(f"stage-p/logs/{logname}.log", "w"), stderr=subprocess.STDOUT)

def finish(key):
    c, d = key; v = live.pop(key)
    r1 = sh(["python3", "-B", "stage-p/tools-global/sp.py", "attrib", "--root", f"{c}-{d}"], f"stage-p/audits/g-attrib-{c}-{d}.json")
    r2 = sh(["python3", "-B", "stage-p/tools-global/sp.py", "report", "--root", f"{c}-{d}"], f"stage-p/audits/g-report-{c}-{d}.json")
    r3 = sh(["python3", "-B", "stage-p/tools/rp_con.py", "audit", "--case", c, "--draw", str(d), "--host", v["B"]],
            f"stage-p/audits/m2c-{c}-{d}.json")
    log(f"finished {c}-{d}: g rc={v['g'].returncode} learner rc={v['c'].returncode} m2c rc={v['m'].returncode}; "
        f"attrib rc={r1} report rc={r2} audit rc={r3}")
    post.append(f"{c}-{d}")

t_end = time.time() + BOUND
while time.time() < t_end and (queue or live):
    for key in list(live):
        v = live[key]
        if all(v[k].poll() is not None for k in ("g", "c", "m")):
            finish(key)
    committed = o_alive() + reserve() + 2 * max(len(live), g_alive())
    if queue and committed + 2 <= 10 and len(live) < 4:
        c, d = queue[0]
        usedA = {v["A"] for v in live.values()}; usedB = {v["B"] for v in live.values()}
        ld = {h: load(h) for h in HOSTS}
        candA = sorted([h for h in HOSTS if h not in usedA and ld[h] <= 32], key=ld.get)
        ok = False
        if candA:
            A = candA[0]
            candB = sorted([h for h in HOSTS if h != A and h not in usedB and ld[h] <= 32], key=ld.get)
            if candB:
                B = candB[tries.get(f"{c}-{d}", 0) % len(candB)]; tag = f"{c}-{d}"
                rcs = [sh(["python3", "-B", "stage-p/tools-global/sp.py", "stage", "--root", tag], f"stage-p/logs/pre-stage-{tag}.json"),
                       sh(["python3", "-B", "stage-p/tools-global/sp.py", "preflight", "--root", tag, "--host", A], f"stage-p/logs/pre-g-{tag}.json"),
                       sh(["python3", "-B", "stage-p/tools/rp_con.py", "preflight", "--case", c, "--draw", str(d), "--host", B], f"stage-p/logs/pre-c-{tag}.json"),
                       sh(["python3", "-B", "stage-p/tools/rp_con.py", "plan-check", "--case", c], f"stage-p/logs/pre-plan-{tag}.json")]
                if any(rcs):
                    tries[tag] = tries.get(tag, 0) + 1
                    log(f"preflight {tag} A={A} B={B} rcs={rcs} (try {tries[tag]})")
                    if tries[tag] >= 8:
                        queue.pop(0); log(f"{tag} NOT launched after eight refused preflights")
                else:
                    queue.pop(0)
                    g = spawn(f"rp-g-{tag}", ["python3", "-B", "stage-p/tools-global/sp.py", "run", "--root", tag, "--host", A])
                    cl = spawn(f"rp-c-{tag}", ["python3", "-B", "stage-p/tools/rp_con.py", "learn", "--case", c, "--draw", str(d), "--host", B])
                    m = spawn(f"rp-m2c-{tag}", ["python3", "-B", "stage-p/tools/rp_m2c2.py", "m2c", "--case", c, "--draw", str(d), "--host", B])
                    live[(c, d)] = dict(g=g, c=cl, m=m, A=A, B=B)
                    time.sleep(60)
                    refused = "refused" in open(f"stage-p/logs/rp-c-{tag}.log", errors="replace").read()
                    log(f"launched {tag} global={A} learner/m2c={B} pids={g.pid},{cl.pid},{m.pid} "
                        f"alive={[x.poll() is None for x in (g, cl, m)]} learner_refused={refused} "
                        f"committed_before={committed} loads={ld} (own sessions)")
                    ok = True
        if ok:
            continue
    time.sleep(30)
log(f"dispatcher finished; audited={post}; not launched={queue}; still live={list(live)}")
