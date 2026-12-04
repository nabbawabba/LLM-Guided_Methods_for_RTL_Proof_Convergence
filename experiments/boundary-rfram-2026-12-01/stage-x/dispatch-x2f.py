#!/usr/bin/env python3
"""Client-side launcher for the Stage X "long run with feedback inputs" amendment (variant rcasf, BC only, N = 10,
3,600 s clock, diagnostic). Launch orchestration only: rx_long_f.py runs unchanged, one cell per host,
every driver in its own session, with stage-z/bin first on PATH (ssh keep-alive shim). Shares the project gate
with the Stage AA driver (at most five sessions) and the generalisation rehearsal (one)."""
import os, subprocess, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
LOG = "stage-x/dispatch-x2f.log"
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
BOUND = 6 * 3600
queue = [("BC", c, 1) for c in ["add", "bge", "jalr", "xori", "srai", "sw"]]  # rcasf, N = 10, long window (diagnostic)
running, done, tries = {}, [], {}
rot = 0

def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + m
    open(LOG, "a").write(line + "\n"); print(line, flush=True)

def ssh(h, cmd):
    try:
        return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", h, cmd],
                              capture_output=True, text=True, timeout=25, env=ENV).stdout.strip()
    except Exception:
        return ""

def slots():
    o = ssh("eda-2", f"ls -a {FP}/.jasper-run-slots | grep -vc '^\\.'")
    return int(o) if o.isdigit() else 99

def load(h):
    try: return float(ssh(h, "cut -d' ' -f1 /proc/loadavg"))
    except ValueError: return 999.0

t_end = time.time() + BOUND
while time.time() < t_end and (queue or running):
    for h in list(running):
        cell, p = running[h]
        if p.poll() is not None:
            log(f"ended {cell} host={h} rc={p.returncode}"); done.append(cell); del running[h]
    free = [h for h in HOSTS if h not in running]
    started = False
    if queue and free and slots() <= 7:
        ld = {h: load(h) for h in free}
        order = sorted(ld, key=ld.get); h = order[rot % len(order)]; rot += 1
        if ld[h] <= 32:
            a, c, d = queue[0]; cell = f"rx-bc-{c}-rcasf-n10-{d}"
            with open(f"stage-x/logs/{cell}.preflight.json", "w") as f:
                rc = subprocess.run(["python3", "-B", "stage-x/tools/rx_long_f.py", "preflight", "--host", h, "--variant", "rcasf", "--max-c-rounds", "10", "--cell", cell],
                                    stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=ENV).returncode
            if rc != 0:
                tries[cell] = tries.get(cell, 0) + 1
                if tries[cell] % 20 == 1: log(f"preflight {cell} host={h} rc={rc} (try {tries[cell]})")
                if tries[cell] >= 2000: queue.pop(0); log(f"{cell} NOT launched after 2000 refused preflights")
            else:
                queue.pop(0); rot = 0
                p = subprocess.Popen(["python3", "-B", "stage-x/tools/rx_long_f.py", "run", "--case", c, "--host", h, "--variant", "rcasf", "--max-c-rounds", "10"] + (["--draw", "2"] if d == 2 else []),
                                     start_new_session=True, stdin=subprocess.DEVNULL, env=ENV,
                                     stdout=open(f"stage-x/logs/{cell}.log", "w"), stderr=subprocess.STDOUT)
                time.sleep(45)
                running[h] = (cell, p)
                log(f"launched {cell} host={h} pid={p.pid} load={ld[h]} alive={p.poll() is None} "
                    f"cell_dir={os.path.isdir(f'stage-x/cells/{cell}')} (own session)")
                started = True
    if not started:
        time.sleep(30)
log(f"dispatcher finished; done={done}; not launched={queue}; still running={[c for c, _ in running.values()]}")
