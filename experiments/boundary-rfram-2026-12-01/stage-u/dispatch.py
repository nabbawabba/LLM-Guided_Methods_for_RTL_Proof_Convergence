#!/usr/bin/env python3
"""Client-side launcher for Stage U (ANDI, SB, SLT; all arms). Launch orchestration only: the
stage tools run unchanged, every cell in its own session (B0 calls detached on the server), so
stopping this process never stops a cell. Order: the three BH + M2-con case-draws, then the six
BC / M1 cells, then the six B0 calls. Sessions committed = reserve (stage-u/reserve.txt, other
stages) + 2 per live case-draw + 1 per live local cell + 1 per live B0 call, never above ten."""
import json, os, subprocess, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
SU = FP + "/artifacts/boundary-rfram-20261201/stage-u"
MODEL_HOSTS = ["eda-2", "eda-3", "eda-4"]     # eda-1 dropped ssh twice: used for B0 only (detached on the server)
LOG = "stage-u/dispatch.log"
BOUND = 6 * 3600
CASES = ["andi", "sb", "slt"]
tasks = [("cd", c, 1) for c in CASES] + [("loc", c, l) for c in CASES for l in ("M1R", "BC")] + \
        [("b0", c, s) for s in (1800, 3600) for c in CASES]
tries = {}
live = []   # dicts: kind, name, cost, procs/until, hosts

def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + m
    open(LOG, "a").write(line + "\n"); print(line, flush=True)

def sh(cmd, out):
    with open(out, "w") as f:
        return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode

def ssh(h, cmd, timeout=25):
    try:
        return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", h, cmd],
                              capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ""

def load(h):
    try: return float(ssh(h, "cut -d' ' -f1 /proc/loadavg"))
    except ValueError: return 999.0

def slots():
    o = ssh("eda-2", f"ls -a {FP}/.jasper-run-slots | grep -vc '^\\.'")
    return int(o) if o.isdigit() else 99

def reserve():
    try: return int(open("stage-u/reserve.txt").read().strip())
    except Exception: return 4

def spawn(name, cmd):
    return subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                            stdout=open(f"stage-u/logs/{name}.log", "w"), stderr=subprocess.STDOUT)

def reap():
    for t in list(live):
        if t["kind"] == "b0":
            if time.time() >= t["until"]:
                live.remove(t); log(f"b0 window over {t['name']}")
        elif all(p.poll() is not None for p in t["procs"]):
            live.remove(t)
            if t["kind"] == "cd":
                c = t["case"]; tag = f"{c}-1"
                r1 = sh(["python3", "-B", "stage-u/tools-global/su_g.py", "attrib", "--root", tag], f"stage-u/audits/g-attrib-{tag}.json")
                r2 = sh(["python3", "-B", "stage-u/tools-global/su_g.py", "report", "--root", tag], f"stage-u/audits/g-report-{tag}.json")
                r3 = sh(["python3", "-B", "stage-u/tools/su_con.py", "audit", "--case", c, "--draw", "1", "--host", t["B"]], f"stage-u/audits/m2c-{tag}.json")
                log(f"finished case-draw {tag}: rcs={[p.returncode for p in t['procs']]} attrib rc={r1} report rc={r2} audit rc={r3}")
            else:
                log(f"ended {t['name']} rc={t['procs'][0].returncode}")

t_end = time.time() + BOUND
while time.time() < t_end and (tasks or live):
    reap()
    committed = reserve() + sum(t["cost"] for t in live)
    launched = False
    if tasks:
        kind, c, x = tasks[0]
        cost = 2 if kind == "cd" else 1
        if committed + cost <= 10 and slots() + cost <= 10:
            usedA = {t["A"] for t in live if t["kind"] == "cd"}
            usedB = {t["B"] for t in live if t["kind"] in ("cd", "loc")}
            if kind == "cd":
                tag = f"{c}-{x}"
                ld = {h: load(h) for h in MODEL_HOSTS}
                candA = sorted([h for h in MODEL_HOSTS if h not in usedA and ld[h] <= 32], key=ld.get)
                pair = None
                for A in candA:
                    cb = sorted([h for h in MODEL_HOSTS if h != A and h not in usedB and ld[h] <= 32], key=ld.get)
                    if cb: pair = (A, cb[0]); break
                if pair:
                    A, B = pair
                    rcs = [sh(["python3", "-B", "stage-u/tools-global/su_g.py", "stage", "--root", tag], f"stage-u/logs/pre-stage-{tag}-{tries.get(tag,0)}.json"),
                           sh(["python3", "-B", "stage-u/tools-global/su_g.py", "preflight", "--root", tag, "--host", A], f"stage-u/logs/pre-g-{tag}-{tries.get(tag,0)}.json"),
                           sh(["python3", "-B", "stage-u/tools/su_con.py", "preflight", "--case", c, "--draw", str(x), "--host", B], f"stage-u/logs/pre-c-{tag}-{tries.get(tag,0)}.json")]
                    if any(rcs):
                        tries[tag] = tries.get(tag, 0) + 1; log(f"preflight {tag} A={A} B={B} rcs={rcs} (try {tries[tag]})")
                        if tries[tag] >= 6: tasks.pop(0); log(f"{tag} NOT launched after six refused preflights")
                    else:
                        tasks.pop(0)
                        procs = [spawn(f"ru-g-{tag}", ["python3", "-B", "stage-u/tools-global/su_g.py", "run", "--root", tag, "--host", A]),
                                 spawn(f"ru-c-{tag}", ["python3", "-B", "stage-u/tools/su_con.py", "learn", "--case", c, "--draw", str(x), "--host", B]),
                                 spawn(f"ru-m2c-{tag}", ["python3", "-B", "stage-u/tools/su_con.py", "m2c", "--case", c, "--draw", str(x), "--host", B])]
                        live.append(dict(kind="cd", name=tag, case=c, cost=2, procs=procs, A=A, B=B))
                        time.sleep(60)
                        refused = "refused" in open(f"stage-u/logs/ru-c-{tag}.log", errors="replace").read()
                        log(f"launched case-draw {tag} global={A} learner/m2c={B} alive={[p.poll() is None for p in procs]} learner_refused={refused} committed_before={committed} loads={ld}")
                        launched = True
            elif kind == "loc":
                cell = f"ru-{'bc' if x == 'BC' else 'm1r'}-{c}-1"
                ld = {h: load(h) for h in MODEL_HOSTS if h not in usedB}
                ok = [h for h in ld if ld[h] <= 32]
                if ok:
                    h = min(ok, key=ld.get)
                    rc = sh(["python3", "-B", "stage-u/tools/ru_local.py", "preflight", "--host", h, "--cell", cell], f"stage-u/logs/{cell}.preflight.json")
                    if rc != 0:
                        tries[cell] = tries.get(cell, 0) + 1; log(f"preflight {cell} host={h} rc={rc} (try {tries[cell]})")
                        if tries[cell] >= 10: tasks.pop(0); log(f"{cell} NOT launched after ten refused preflights")
                    else:
                        tasks.pop(0)
                        p = spawn(cell, ["python3", "-B", "stage-u/tools/ru_local.py", "run", "--label", x, "--case", c, "--host", h])
                        live.append(dict(kind="loc", name=cell, cost=1, procs=[p], B=h))
                        time.sleep(45)
                        log(f"launched {cell} host={h} alive={p.poll() is None} cell_dir={os.path.isdir(f'stage-u/cells/{cell}')} committed_before={committed}")
                        launched = True
            else:
                hosts = ["eda-1"] + MODEL_HOSTS
                ld = {h: load(h) for h in hosts}
                h = min(ld, key=ld.get)
                if ld[h] <= 32:
                    g = slots()
                    tasks.pop(0)
                    ssh(h, f"cd /; setsid nohup bash {SU}/b0-tools/ub0run.sh b {c} {x} {g} </dev/null >{SU}/logs/b0-{c}-{x}.nohup.log 2>&1 &")
                    live.append(dict(kind="b0", name=f"b0-{c}-{x}", cost=1, until=time.time() + x + 240))
                    time.sleep(30)
                    log(f"launched b0-{c}-{x} host={h} gate={g} committed_before={committed} (detached on the server)")
                    launched = True
    if not launched:
        time.sleep(30)
log(f"dispatcher finished; not launched={tasks}; still live={[t['name'] for t in live]}")
