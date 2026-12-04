#!/usr/bin/env python3
"""Client-side launcher for Stage O (second draws of BC and M1). Launch orchestration only: it
runs ro_local.py unchanged, one cell per host, every driver in its own session, so
stopping this process never stops a cell. Bounded; a refused preflight is retried on a later pass
only because the lane or load gate may have cleared."""
import json, os, subprocess, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
HOSTS = ["eda-1", "eda-2", "eda-3", "eda-4"]
LOG = "stage-o/dispatch.log"
BOUND = 5 * 3600
SLOT_CEIL = 8          # launch only when the shared gate holds at most this many sessions
queue = [(l, c) for c in ["add", "xori", "srai", "sw", "jalr", "bge"] for l in ["M1R", "BC"]]
running = {}           # host -> (cell, Popen)
done = []

def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + m
    open(LOG, "a").write(line + "\n"); print(line, flush=True)

def ssh(h, cmd):
    try:
        return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", h, cmd],
                              capture_output=True, text=True, timeout=25).stdout.strip()
    except Exception:
        return ""

def slots():
    o = ssh("eda-2", f"ls {FP}/.jasper-run-slots | wc -l")
    return int(o) if o.isdigit() else 99

def load(h):
    try: return float(ssh(h, "cut -d' ' -f1 /proc/loadavg"))
    except ValueError: return 999.0

t_end = time.time() + BOUND
while time.time() < t_end and (queue or running):
    for h in list(running):
        cell, p = running[h]
        if p.poll() is not None:
            log(f"ended {cell} host={h} rc={p.returncode}")
            done.append(cell); del running[h]
    free = [h for h in HOSTS if h not in running]
    if queue and free and slots() <= SLOT_CEIL:
        ld = {h: load(h) for h in free}
        h = min(ld, key=ld.get)
        if ld[h] <= 32:
            label, case = queue[0]
            cell = f"ro-{'bc' if label == 'BC' else 'm1r'}-{case}-1"
            with open(f"stage-o/logs/{cell}.preflight.json", "w") as f:
                rc = subprocess.run(["python3", "-B", "stage-o/tools/ro_local.py", "preflight", "--host", h,
                                     "--cell", cell], stdout=f, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL).returncode
            if rc != 0:
                log(f"preflight {cell} host={h} rc={rc}; will retry on a later pass")
            else:
                queue.pop(0)
                p = subprocess.Popen(["python3", "-B", "stage-o/tools/ro_local.py", "run", "--label", label,
                                      "--case", case, "--host", h], start_new_session=True,
                                     stdin=subprocess.DEVNULL, stdout=open(f"stage-o/logs/{cell}.log", "w"),
                                     stderr=subprocess.STDOUT)
                time.sleep(45)
                running[h] = (cell, p)
                log(f"launched {cell} host={h} pid={p.pid} load={ld[h]} alive={p.poll() is None} "
                    f"cell_dir={os.path.isdir(f'stage-o/cells/{cell}')} (own session)")
                continue
    time.sleep(30)
log(f"dispatcher finished; done={done}; not launched={queue}; still running={[c for c, _ in running.values()]}")
