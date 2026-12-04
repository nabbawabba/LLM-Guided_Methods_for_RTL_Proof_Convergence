#!/usr/bin/env python3
"""Client-side launcher for Stage Z (second draws on rf_ram, 1,800 s). Launch orchestration only, derived
from stage-u/dispatch.py: the Stage U tools run unchanged with draw 2, every cell in its own session (B0
calls detached on the server), so stopping this process never stops a cell. Queue: three BH + M2-con
case-draws, seven B0 second runs, six BC / M1 cells; the first launchable task is taken. Sessions committed
= 2 per live case-draw + 1 per live BC/M1 cell + 1 per live B0 call, never above ten. B0 calls wait for the
approval file stage-z/b0-approved (written after the script has been checked)."""
import os, subprocess, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
SZ = FP + "/artifacts/boundary-rfram-20261201/stage-z"
MODEL_HOSTS = ["eda-2", "eda-3", "eda-4"]
LOG = "stage-z/dispatch.log"
BOUND = 6 * 3600
DRAW = 2
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
tasks = [("cd", c, DRAW) for c in ("andi", "sb", "slt")] + \
        [("b0", c, 1800) for c in ("srai", "jalr", "sw", "bge", "andi", "sb", "slt")] + \
        [("loc", c, l) for c in ("andi", "sb", "slt") for l in ("M1R", "BC")]
tries = {}
live = []

def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + m
    open(LOG, "a").write(line + "\n"); print(line, flush=True)

def sh(cmd, out):
    with open(out, "w") as f:
        return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=ENV).returncode

def ssh(h, cmd, timeout=25):
    try:
        return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", h, cmd],
                              capture_output=True, text=True, timeout=timeout, env=ENV).stdout.strip()
    except Exception:
        return ""

def load(h):
    try: return float(ssh(h, "cut -d' ' -f1 /proc/loadavg"))
    except ValueError: return 999.0

def slots():
    o = ssh("eda-2", f"ls -a {FP}/.jasper-run-slots | grep -vc '^\\.'")
    return int(o) if o.isdigit() else 99

def spawn(name, cmd):
    return subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL, env=ENV,
                            stdout=open(f"stage-z/logs/{name}.log", "w"), stderr=subprocess.STDOUT)

def reap():
    for t in list(live):
        if t["kind"] == "b0":
            if time.time() >= t["until"]:
                live.remove(t); log(f"b0 window over {t['name']}")
        elif all(p.poll() is not None for p in t["procs"]):
            live.remove(t)
            if t["kind"] == "cd":
                c = t["case"]; tag = f"{c}-{DRAW}"
                r1 = sh(["python3", "-B", "stage-u/tools-global/su_g.py", "attrib", "--root", tag], f"stage-z/logs/g-attrib-{tag}.json")
                r2 = sh(["python3", "-B", "stage-u/tools-global/su_g.py", "report", "--root", tag], f"stage-z/logs/g-report-{tag}.json")
                r3 = sh(["python3", "-B", "stage-u/tools/su_con.py", "audit", "--case", c, "--draw", str(DRAW), "--host", t["B"]], f"stage-z/logs/m2c-audit-{tag}.json")
                log(f"finished case-draw {tag}: rcs={[p.returncode for p in t['procs']]} attrib rc={r1} report rc={r2} audit rc={r3}")
            else:
                log(f"ended {t['name']} rc={t['procs'][0].returncode}")

def try_launch(task, committed):
    kind, c, x = task
    cost = 2 if kind == "cd" else 1
    if committed + cost > 10 or slots() + cost > 10:
        return False
    usedA = {t["A"] for t in live if t["kind"] == "cd"}
    usedB = {t["B"] for t in live if t["kind"] in ("cd", "loc")}
    if kind == "cd":
        tag = f"{c}-{x}"
        ld = {h: load(h) for h in MODEL_HOSTS}
        pair = None
        for A in sorted([h for h in MODEL_HOSTS if h not in usedA and ld[h] <= 32], key=ld.get):
            cb = sorted([h for h in MODEL_HOSTS if h != A and h not in usedB and ld[h] <= 32], key=ld.get)
            if cb: pair = (A, cb[0]); break
        if not pair:
            return False
        A, B = pair
        n = tries.get(tag, 0)
        rcs = [sh(["python3", "-B", "stage-u/tools-global/su_g.py", "stage", "--root", tag], f"stage-z/logs/pre-stage-{tag}-{n}.json"),
               sh(["python3", "-B", "stage-u/tools-global/su_g.py", "preflight", "--root", tag, "--host", A], f"stage-z/logs/pre-g-{tag}-{n}.json"),
               sh(["python3", "-B", "stage-u/tools/su_con.py", "preflight", "--case", c, "--draw", str(x), "--host", B], f"stage-z/logs/pre-c-{tag}-{n}.json")]
        if any(rcs):
            tries[tag] = n + 1; log(f"preflight {tag} A={A} B={B} rcs={rcs} (try {tries[tag]})")
            if tries[tag] >= 6: tasks.remove(task); log(f"{tag} NOT launched after six refused preflights")
            return False
        tasks.remove(task)
        procs = [spawn(f"ru-g-{tag}", ["python3", "-B", "stage-u/tools-global/su_g.py", "run", "--root", tag, "--host", A]),
                 spawn(f"ru-c-{tag}", ["python3", "-B", "stage-u/tools/su_con.py", "learn", "--case", c, "--draw", str(x), "--host", B]),
                 spawn(f"ru-m2c-{tag}", ["python3", "-B", "stage-u/tools/su_con.py", "m2c", "--case", c, "--draw", str(x), "--host", B])]
        live.append(dict(kind="cd", name=tag, case=c, cost=2, procs=procs, A=A, B=B))
        time.sleep(60)
        refused = "refused" in open(f"stage-z/logs/ru-c-{tag}.log", errors="replace").read()
        log(f"launched case-draw {tag} global={A} learner/m2c={B} alive={[p.poll() is None for p in procs]} learner_refused={refused} committed_before={committed} loads={ld}")
        return True
    if kind == "loc":
        cell = f"ru-{'bc' if x == 'BC' else 'm1r'}-{c}-{DRAW}"
        ld = {h: load(h) for h in MODEL_HOSTS if h not in usedB}
        ok = [h for h in ld if ld[h] <= 32]
        if not ok:
            return False
        h = min(ok, key=ld.get)
        tasks.remove(task)
        p = spawn(cell, ["python3", "-B", "stage-u/tools/ru_local.py", "run", "--label", x, "--case", c, "--host", h, "--draw", str(DRAW)])
        live.append(dict(kind="loc", name=cell, cost=1, procs=[p], B=h))
        time.sleep(45)
        log(f"launched {cell} host={h} alive={p.poll() is None} cell_dir={os.path.isdir(f'stage-u/cells/{cell}')} committed_before={committed}")
        return True
    if not os.path.exists("stage-z/b0-approved"):
        return False
    hosts = ["eda-1"] + MODEL_HOSTS
    ld = {h: load(h) for h in hosts}
    h = min(ld, key=ld.get)
    if ld[h] > 32:
        return False
    g = slots()
    tasks.remove(task)
    ssh(h, f"cd /; setsid nohup bash {SZ}/b0-tools/zb0run.sh b {c} {x} {g} </dev/null >{SZ}/logs/b0-{c}-{x}.nohup.log 2>&1 &")
    live.append(dict(kind="b0", name=f"b0-{c}-{x}", cost=1, until=time.time() + x + 240))
    time.sleep(30)
    started = ssh(h, f"cat {SZ}/b0-1800-r2-calls/{c}/call.started 2>/dev/null")
    log(f"launched b0-{c}-{x} host={h} gate={g} committed_before={committed} started='{started}' (detached on the server)")
    return True

t_end = time.time() + BOUND
log(f"dispatcher start; tasks={tasks}")
while time.time() < t_end and (tasks or live):
    reap()
    launched = False
    failed_kinds = set()
    for task in list(tasks):
        if task[0] in failed_kinds:
            continue
        committed = sum(t["cost"] for t in live)
        if try_launch(task, committed):
            launched = True
            break
        failed_kinds.add(task[0])
    if not launched:
        time.sleep(30)
log(f"dispatcher finished; not launched={tasks}; still live={[t['name'] for t in live]}")
