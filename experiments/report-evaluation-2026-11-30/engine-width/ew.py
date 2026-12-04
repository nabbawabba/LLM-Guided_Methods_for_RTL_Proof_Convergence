#!/usr/bin/env python3
"""Engine-width pilot (PROTOCOL.md v3, WIDTH8.md): fixed 2, 4 and 8 engine jobs on archived SERV Tcl.

Run on the server from the experiment worktree worktrees/fixed-engine-width (branch experiment/fixed-engine-width,
runner patched to accept 1..8 jobs, default 2), with PYTHONPATH=.:src; civ.runner is imported from it.

  ew.py check                                    zero Jasper: verify every source run and audit its Tcl paths
  ew.py prepare --wave W [--limit L] [--order 2,4,8,8,4,2] [--workloads W1b,W3,W4|none] [--extra-consumer DIR]
                                                 zero Jasper: write the wave's scripts and plan (exclusive). Any
                                                 order of >= 2 widths from (2, 4, 8), each equally often, is
                                                 accepted (e.g. a focused 2,8,8,2 comparison)
  ew.py run --wave W [--max-runs N]              execute the plan in order, one Jasper call at a time; a per-host
                                                 lock forbids a second run process on the same host
  ew.py summarize --wave W                       zero Jasper: determined/censored by width, then per-run table
  ew.py find-cex --job JOB_DIR                   zero Jasper: round-1 original-target consumers with an abstract CEX

Width has ONE mechanism: runner.run(..., jobs=N). The runner writes `set ::civ::engine_jobs N; civ::limits` into its
launch.tcl (support/civ.tcl sets proofgrid max jobs and max local jobs to N; civ::prove re-applies them) and records
engine_jobs N in the run manifest. The script adds no width setting. It only emits Jasper's own readback of
get_proofgrid_max_jobs / _max_local_jobs / get_engine_mode at its start and end. Data requires: manifest engine_jobs,
both readbacks and (when it prints a number) jg.log "max engine jobs" all equal N. The only other change is the
single `set_prove_time_limit` line (stage limit L, identical in every arm). Permission (manifest/readback) is
reported apart from use (jg.log engines and engine jobs started, sampled cores).
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import threading
import time

LIMIT_LINE = re.compile(r"^set_prove_time_limit (\d+)s$", re.M)
JOBS = (2, 4, 8)                      # v3 (WIDTH8.md): the evaluated fixed widths; the runner fork caps at 8
DEFAULT_ORDER = "2,4,8,8,4,2"         # passes; each width twice, mirrored. Two-width orders (e.g. 2,8,8,2) allowed
DEFAULT_LIMIT = 90
WATCHDOG_MARGIN = 150
QUEUE_TIMEOUT = 900
LOAD_WAIT, LOAD_POLL = 900, 30
MAX_SLOTS_BEFORE = 8
AREA = "artifacts/report-evaluation-20261130/engine-width"
NB = "artifacts/mechanism-iteration-20261130/matched-global/native-budget/qb-sw-0"
FC = "artifacts/mechanism-iteration-20261130/fresh-companion/fc-xori-1"
H = "h_rvfi_valid_aligned_idle_pc"
WORKLOADS = {
    "W1a": {"kind": "connected_original_both_targets", "case": "serv_insn_sw", "cell": NB, "stage": "root/p0"},
    "W1b": {"kind": "connected_original_both_targets", "case": "serv_insn_xori", "cell": FC, "stage": "root/p0"},
    "W2": {"kind": "connected_direct_h", "case": "serv_insn_sw", "cell": NB, "stage": f"long-{H}/solve"},
    "W3": {"kind": "cut_qh_consumer", "case": "serv_insn_sw", "cell": NB, "loop": f"loop-{H}"},
    "W4": {"kind": "connected_final_short_probe", "case": "serv_insn_sw", "cell": NB, "stage": "final-bh/solve",
           "final_record": "final-bh/result.json"},
}
ORDER = ("W1a", "W1b", "W2", "W3", "W4")
CERT_KINDS = {"direct_global", "direct_long", "modular_q_eq_h"}


class Stop(Exception):
    """A registered stopping condition (the wave is left resumable)."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


def workspace():
    root = os.environ.get("CIV_WORKSPACE_ROOT")
    if not root:
        raise SystemExit("set CIV_WORKSPACE_ROOT")
    return Path(root).resolve()


def out_area():
    return workspace() / AREA


# --- path hygiene (static audit of the archived Tcl and every Tcl file it sources) --------------------------------
ABS = re.compile(r'(?<![\w.$])(/[^\s"{}\[\];]+)')
WRITE = re.compile(r'(?<![\w-])-(file|vcd|dir|proj)\b|\bopen\b[^\n]*\s[wa]\+?(\s|\]|$)|\bsave\b|\bwrite\b'
                   r'|\bexec\b|\bfile\s+(delete|copy|rename|mkdir|link)\b')
OUTPUT_NAME = re.compile(r'(?<![\w-])-(?:file|vcd)\s+"?([^\s"\]]+)')
# Native settings that would override the stage limit or the width the runner applies; refused in archived Tcl.
OVERRIDE = re.compile(r'(?<![\w-])-time_limit\b|\bset_prove_per_property|\bset_proofgrid|\bset_engine_mode'
                      r'|::civ::engine_jobs')
SOURCE = re.compile(r'^\s*source\s+"?(/[^\s"]+\.tcl)"?')


def path_audit(script, max_files=40):
    """Absolute paths used by a script (and the Tcl files it sources): reads (with sha) and writes.

    A write-context absolute path, or a native override of limit/width/engines, refuses the workload: every output
    must be relative, i.e. resolve under the fresh runner run directory (the runner starts Jasper with cwd = run dir).
    """
    seen, queue = [], [Path(script)]
    reads, writes, overrides, outputs = {}, [], [], []
    while queue and len(seen) < max_files:
        f = queue.pop(0)
        if f in seen:
            continue
        seen.append(f)
        for no, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if OVERRIDE.search(s):
                overrides.append({"file": str(f), "line": no, "text": s[:200]})
            tokens = ABS.findall(s)
            if WRITE.search(s):
                writes += [{"file": str(f), "line": no, "path": t} for t in tokens]
                outputs += [n for n in OUTPUT_NAME.findall(s) if not n.startswith("/")]
                continue
            for t in tokens:
                if t.startswith("/dev/"):
                    continue
                p = Path(t)
                reads[t] = sha(p.read_bytes()) if p.is_file() else ("dir" if p.is_dir() else "absent")
            m = SOURCE.match(s)
            if m and Path(m.group(1)).is_file():
                queue.append(Path(m.group(1)))
    return {"files_scanned": [str(f) for f in seen], "reads": reads, "writes": writes, "overrides": overrides,
            "relative_outputs": sorted(set(outputs)),
            "complete": not queue}


def audit_problems(audit):
    problems = []
    if audit["writes"]:
        problems.append(f"absolute write paths {[w['path'] for w in audit['writes']][:5]}")
    if audit["overrides"]:
        problems.append(f"native overrides {[o['text'] for o in audit['overrides']][:3]}")
    if any(v == "absent" for v in audit["reads"].values()):
        problems.append(f"absent read paths {[k for k, v in audit['reads'].items() if v == 'absent'][:5]}")
    if not audit["complete"]:
        problems.append("source chain longer than the scan bound")
    return problems


def reads_unchanged(reads):
    """Names of audited read files whose bytes changed (immutability of every archived input)."""
    return [p for p, h in reads.items() if h not in ("dir", "absent") and
            (not Path(p).is_file() or sha(Path(p).read_bytes()) != h)]


# --- sources (read only) ---------------------------------------------------------------------------------------
def resolve(name, spec, ws):
    cell = ws / spec["cell"]
    prov = {"workload": name, "kind": spec["kind"], "case": spec.get("case"), "cell": str(cell)}
    if "loop" in spec:
        data = load(cell / spec["loop"] / "loop.json")
        phase = Path(data["rounds"][0]["consumer"])
        rec = load(phase / "record.json")
        if not rec.get("goal") or rec.get("contracts") or rec.get("local_helpers"):
            raise SystemExit(f"{name}: {phase} is not a zero-contract Q=H consumer")
        if rec.get("cut_valid") is not True:
            raise SystemExit(f"{name}: {phase} record is not cut_valid")
        script, run_dir = phase / "script.tcl", Path(rec["call"]["run_dir"])
        prov.update(phase=str(phase), goal_key=rec["goal"].get("helper_key"), goal=rec["goal"].get("name"),
                    record_prove_seconds=rec.get("prove_seconds"),
                    archived_verdicts={k: v.get("verdict") for k, v in (rec.get("targets") or {}).items()})
    else:
        stage = cell / spec["stage"]
        script, run_dir = stage / "script.tcl", Path(load(stage / "call.json")["run_dir"])
        prov["stage"] = str(stage)
    if spec.get("final_record"):
        fin = load(cell / spec["final_record"])
        certs = (fin.get("original") or {}).get("certificates") or []
        if fin.get("status") != "completed" or not certs or {c.get("kind") for c in certs} - CERT_KINDS:
            raise SystemExit(f"{name}: the final record is not a completed final on certified facts")
        prov["certified_assumes"] = [{"candidate_id": c.get("candidate_id"), "kind": c.get("kind")} for c in certs]
    return script, run_dir, verify_source(name, script, run_dir, prov)


def verify_source(name, script, run_dir, prov):
    data = script.read_bytes()
    manifest, result = load(run_dir / "manifest.json"), load(run_dir / "result.json")
    if manifest.get("script_sha256") != sha(data) or Path(manifest.get("script", "")).resolve() != script.resolve():
        raise SystemExit(f"{name}: retained script is not the one its run executed")
    if result.get("outcome") != "completed":
        raise SystemExit(f"{name}: source run outcome {result.get('outcome')}")
    limits = LIMIT_LINE.findall(data.decode())
    if len(limits) != 1:
        raise SystemExit(f"{name}: expected one prove-limit line, found {limits}")
    audit = path_audit(script)
    problems = audit_problems(audit)
    if problems:
        raise SystemExit(f"{name}: path audit refused: {problems}")
    prov.update(script=str(script), script_sha256=sha(data), source_run_id=manifest.get("run_id"),
                source_limit=int(limits[0]), source_jobs=manifest.get("engine_jobs"),
                source_host=manifest.get("hostname"), source_git=manifest.get("git"),
                source_properties=properties(result.get("events") or []), path_audit=audit)
    return prov


# --- the only script change ------------------------------------------------------------------------------------
HEAD = [
    "# engine-width pilot: width is set by the runner (manifest engine_jobs); this script only reads it back",
    "proc ew_try {args} {if {[catch {uplevel #0 $args} value]} {return unavailable}; return $value}",
]
READBACK = ("civ::emit [dict create event ew_engine_jobs at {at} requested {jobs} "
            "max_jobs [ew_try get_proofgrid_max_jobs] max_local_jobs [ew_try get_proofgrid_max_local_jobs] "
            "engine_mode [ew_try get_engine_mode]]")


def readback(at, jobs):
    return READBACK.replace("{at}", at).replace("{jobs}", str(jobs))


def modify(data, jobs, limit):
    """The archived script with the readback head/tail and the stage limit L; refuses anything else."""
    if jobs not in JOBS or not 1 <= limit <= 900:
        raise ValueError(f"jobs is one of {JOBS} and the stage limit 1..900 s")
    text = data.decode()
    if len(LIMIT_LINE.findall(text)) != 1:
        raise ValueError("expected exactly one prove-limit line")
    body = LIMIT_LINE.sub(f"set_prove_time_limit {limit}s", text, count=1)
    if not body.endswith("\n"):
        body += "\n"
    return ("\n".join(HEAD + [readback("start", jobs)]) + "\n" + body + readback("end", jobs) + "\n").encode()


def diff_against(original, modified, jobs, limit):
    """Proof that only the head, the tail and the single limit line differ (raises otherwise)."""
    o, m = original.decode().splitlines(), modified.decode().splitlines()
    n = len(HEAD) + 1
    if m[:n] != HEAD + [readback("start", jobs)] or m[-1] != readback("end", jobs) or len(m) != len(o) + n + 1:
        raise ValueError("unexpected head, tail or length")
    changed = [(a, b) for a, b in zip(o, m[n:-1]) if a != b]
    if len(changed) != 1 or changed[0][1] != f"set_prove_time_limit {limit}s" or not LIMIT_LINE.fullmatch(changed[0][0]):
        raise ValueError(f"unexpected body difference {changed}")
    return changed


def parse_order(text):
    """Pass widths: at least two distinct widths from JOBS, each used equally often (balanced crossing)."""
    try:
        order = tuple(int(x) for x in text.split(","))
    except ValueError:
        raise SystemExit(f"--order is a comma list of widths from {JOBS}")
    counts = {j: order.count(j) for j in set(order)}
    if set(order) - set(JOBS) or len(counts) < 2 or len(set(counts.values())) != 1:
        raise SystemExit(f"--order uses at least two widths from {JOBS}, each equally often (got {order})")
    return order


def plan_entries(order, workloads):
    entries, seq = [], 0
    for p, jobs in enumerate(order, 1):
        for w in workloads:
            seq += 1
            entries.append({"seq": seq, "pass": p, "workload": w, "jobs": jobs, "name": f"{seq:02d}-{w}-j{jobs}"})
    return entries


# --- evidence ------------------------------------------------------------------------------------------------
def properties(events):
    rows = []
    for e in events:
        if e.get("event") == "property":
            status = e.get("status")
            rows.append({"property": e.get("property"), "query_kind": e.get("query_kind"), "status": status,
                         "determined": status in ("proven", "cex"), "time": e.get("time"),
                         "engine": e.get("engine"), "min_length": e.get("min_length"),
                         "trace_length": e.get("trace_length"), "raw_reason": e.get("raw_reason")})
    return rows


def seconds(value):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)s?", str(value or ""))
    return float(m.group(1)) if m else None


JGLOG = {"max_engine_jobs": re.compile(r"max engine jobs\s*=\s*(\S+)"),
         "per_engine_max_jobs": re.compile(r"proofgrid_per_engine_max_jobs\s*=\s*(\S+)"),
         "engine_mode": re.compile(r"\bengine_mode\s*=\s*(\S+)"),
         "engines_started": re.compile(r"engines started\s*:\s*(\d+)"),
         "engine_jobs_started": re.compile(r"engine jobs started\s*:\s*(\d+)")}


def jg_log_summary(text):
    """Jasper's own session log (jgproject/jg.log): every reported value of the width and engine counters."""
    if text is None:
        return None
    return {k: rx.findall(text) for k, rx in JGLOG.items()}


def classify(result, jobs, limit, manifest=None, jglog=None):
    events = result.get("events") or []
    back = {e.get("at"): {k: e.get(k) for k in ("requested", "max_jobs", "max_local_jobs", "engine_mode")}
            for e in events if e.get("event") == "ew_engine_jobs"}
    policy = [{k: e.get(k) for k in ("purpose", "prove_time_limit", "engine_mode")}
              for e in events if e.get("event") == "proof_policy"]
    problems = []
    if result.get("outcome") != "completed":
        problems.append(f"run outcome {result.get('outcome')}")
    if manifest is None or manifest.get("engine_jobs") != jobs:
        problems.append(f"manifest engine_jobs {None if manifest is None else manifest.get('engine_jobs')} != {jobs}")
    for at in ("start", "end"):
        r = back.get(at)
        if r is None:
            problems.append(f"no {at} width readback")
        elif r.get("max_jobs") == "unavailable" or r.get("max_local_jobs") == "unavailable":
            problems.append(f"{at} width readback unavailable")
        elif str(r.get("max_jobs")) != str(jobs) or str(r.get("max_local_jobs")) != str(jobs):
            problems.append(f"{at} width readback {r.get('max_jobs')}/{r.get('max_local_jobs')} != {jobs}")
    if not policy or any(seconds(p.get("prove_time_limit")) != float(limit) for p in policy):
        problems.append(f"proof_policy limit readback {[p.get('prove_time_limit') for p in policy]} != {limit}s")
    for value in (jglog or {}).get("max_engine_jobs", []):
        if value.isdigit() and int(value) != jobs:
            problems.append(f"jg.log max engine jobs {value} != {jobs}")
    props = properties(events)
    return {"readback": back, "policy": policy, "properties": props, "jg_log": jglog, "problems": problems,
            "max_native_time": max([float(p["time"]) for p in props if p.get("time")] or [0.0])}


# --- host and observed use -----------------------------------------------------------------------------------
def loadavg():
    try:
        return [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]]
    except (OSError, ValueError):
        return None


def gate_slots(ws):
    try:
        return sum(1 for _ in (ws / ".jasper-run-slots").iterdir())
    except OSError:
        return None


def proc_table():
    table = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            data = Path(f"/proc/{entry}/stat").read_text()
        except OSError:
            continue
        right = data.rfind(")")
        fields = data[right + 2:].split()
        table[int(entry)] = (int(fields[1]), data[data.find("(") + 1:right], int(fields[11]) + int(fields[12]))
    return table


def descendants(root, table):
    children = {}
    for pid, (ppid, _, _) in table.items():
        children.setdefault(ppid, []).append(pid)
    out, frontier = {}, [root]
    while frontier:
        for c in children.get(frontier.pop(), []):
            out[c] = table[c]
            frontier.append(c)
    return out


class Sampler(threading.Thread):
    """Every 2 s: this harness's descendant processes (the runner's Jasper tree) and their CPU ticks."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop_flag, self.samples, self.max_ticks = threading.Event(), [], {}
        self.tick = os.sysconf("SC_CLK_TCK")

    def run(self):
        last = None
        while not self.stop_flag.is_set():
            now = time.monotonic()
            try:
                desc = descendants(os.getpid(), proc_table())
            except OSError:
                desc = {}
            for pid, (_, _, ticks) in desc.items():
                self.max_ticks[pid] = max(ticks, self.max_ticks.get(pid, 0))
            cores = None
            if last is not None and now > last[0]:
                common = set(desc) & set(last[1])
                cores = sum(desc[p][2] - last[1][p][2] for p in common) / self.tick / (now - last[0])
            names = {}
            for _, name, _ in desc.values():
                names[name] = names.get(name, 0) + 1
            self.samples.append({"t": now, "processes": len(desc), "cores": cores, "names": names})
            last = (now, desc)
            self.stop_flag.wait(2.0)

    def summary(self):
        cores = [s["cores"] for s in self.samples if s["cores"] is not None]
        names = {}
        for s in self.samples:
            for k, v in s["names"].items():
                names[k] = max(v, names.get(k, 0))
        return {"samples": len(self.samples), "peak_processes": max([s["processes"] for s in self.samples] or [0]),
                "peak_cores": max(cores) if cores else None,
                "mean_cores": sum(cores) / len(cores) if cores else None,
                "sampled_cpu_seconds": sum(self.max_ticks.values()) / self.tick, "peak_names": names}


# --- commands --------------------------------------------------------------------------------------------------
def cmd_check(_args):
    ws = workspace()
    out = {name: resolve(name, WORKLOADS[name], ws)[2] for name in ORDER}
    print(json.dumps(out, indent=1, sort_keys=True, default=str))


def resolve_w5(phase):
    rec = load(phase / "record.json")
    verdicts = {k: v.get("verdict") for k, v in (rec.get("targets") or {}).items()}
    if rec.get("goal") or rec.get("contracts") or rec.get("local_helpers") or \
            "abstract_cex_unresolved" not in verdicts.values():
        raise SystemExit("W5 must be a round-1 original-target consumer (no C, H or goal) with an abstract CEX")
    prov = {"workload": "W5", "kind": "cut_consumer_original_cex", "phase": str(phase), "archived_verdicts": verdicts}
    script, run_dir = phase / "script.tcl", Path(rec["call"]["run_dir"])
    return script, run_dir, verify_source("W5", script, run_dir, prov)


def cmd_prepare(args):
    ws = workspace()
    wave = out_area() / args.wave
    order = parse_order(args.order)
    widths = sorted(set(order))
    names = ([] if args.workloads == "none" else args.workloads.split(",")) if args.workloads else list(ORDER)
    if set(names) - set(WORKLOADS):
        raise SystemExit(f"unknown workloads {sorted(set(names) - set(WORKLOADS))}")
    if not names and not args.extra_consumer:
        raise SystemExit("nothing to prepare")
    resolved = {}
    for name in names:
        resolved[name] = resolve(name, WORKLOADS[name], ws)
    if args.extra_consumer:
        resolved["W5"] = resolve_w5(Path(args.extra_consumer))
        names.append("W5")
    wave.mkdir(parents=True, exist_ok=False)               # only after every source verified and audited
    (wave / "scripts").mkdir()
    sources = {}
    for name in names:
        script, _, prov = resolved[name]
        original = script.read_bytes()
        prov["modified"] = {}
        for jobs in widths:
            data = modify(original, jobs, args.limit)
            path = wave / "scripts" / f"{name}-j{jobs}.tcl"
            prov["modified"][str(jobs)] = {"path": str(path), "sha256": sha(data),
                                           "body_diff": diff_against(original, data, jobs, args.limit)}
            with open(path, "xb") as f:
                f.write(data)
        sources[name] = prov
    plan = {"wave": args.wave, "limit": args.limit, "watchdog": args.limit + WATCHDOG_MARGIN, "order": order,
            "widths": widths, "protocol": "v3 (WIDTH8.md)",
            "workloads": names, "entries": plan_entries(order, names), "sources": sources,
            "width_mechanism": "runner.run(jobs=N) only; script reads back", "prepared_on": socket.getfqdn(),
            "prepared_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    with open(wave / "plan.json", "x") as f:
        f.write(json.dumps(plan, indent=1, sort_keys=True, default=str) + "\n")
    print(json.dumps({"wave": args.wave, "limit": args.limit, "order": order, "workloads": names,
                      "runs": len(plan["entries"])}))


def wait_for_room(ws, log):
    started = time.monotonic()
    while True:
        load1, slots, ncpu = (loadavg() or [0])[0], gate_slots(ws), os.cpu_count() or 1
        if load1 <= max(8.0, 0.35 * ncpu) and (slots is None or slots < MAX_SLOTS_BEFORE):
            return {"load": loadavg(), "slots": slots, "ncpu": ncpu, "waited": time.monotonic() - started}
        if time.monotonic() - started > LOAD_WAIT:
            raise Stop(f"host busy for {LOAD_WAIT} s (load1 {load1}, slots {slots}); resume later")
        log(f"waiting: load1 {load1}, slots {slots}")
        time.sleep(LOAD_POLL)


def runner_identity(runner, widths):
    path = Path(runner.__file__).resolve()
    if getattr(runner, "MAX_ENGINE_JOBS", 2) < max(widths):
        raise SystemExit(f"{path} does not accept {max(widths)} engine jobs: use the patched "
                         "experiment/fixed-engine-width worktree")
    support = path.parents[2] / "support" / "civ.tcl"
    return {"runner": str(path), "runner_sha256": sha(path.read_bytes()), "support_sha256": sha(support.read_bytes()),
            "max_engine_jobs": runner.MAX_ENGINE_JOBS, "default_engine_jobs": getattr(runner, "DEFAULT_ENGINE_JOBS", None)}


class HostLock:
    """At most one pilot run process per host (no two width calls at once on a host). Exclusive create; a lock left
    by a crashed process must be removed by hand after checking that no run of this lane is alive on the host."""

    def __init__(self, area):
        self.path = area / f"host-{socket.getfqdn()}.lock"

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            raise SystemExit(f"{self.path} exists: another engine-width run is active on this host (or a stale lock)")
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps({"pid": os.getpid(), "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
        return self

    def __exit__(self, *exc):
        self.path.unlink()


def cmd_run(args):
    with HostLock(out_area()):
        return run_wave(args)


def run_wave(args):
    from civ import runner                     # the experiment worktree's runner (PYTHONPATH=.:src)
    ws = workspace()
    wave = out_area() / args.wave
    plan = load(wave / "plan.json")
    ident = runner_identity(runner, plan["order"])
    results = wave / "results.jsonl"
    done = {json.loads(l)["name"] for l in results.read_text().splitlines()} if results.exists() else set()
    (wave / "runs").mkdir(exist_ok=True)

    def log(msg):
        print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)

    count = 0
    try:
        for e in plan["entries"]:
            if e["name"] in done:
                continue
            if args.max_runs is not None and count >= args.max_runs:
                break
            src = plan["sources"][e["workload"]]
            script = wave / "scripts" / f"{e['workload']}-j{e['jobs']}.tcl"
            if sha(script.read_bytes()) != src["modified"][str(e["jobs"])]["sha256"]:
                raise Stop(f"{script} changed since prepare")
            changed = reads_unchanged(src["path_audit"]["reads"])
            if changed:
                raise Stop(f"archived inputs changed before {e['name']}: {changed[:5]}")
            room = wait_for_room(ws, log)
            sampler, before_cpu = Sampler(), os.times()
            sampler.start()
            t0 = time.monotonic()
            result = runner.run(script, f"ew-{args.wave}-{e['name']}", timeout=plan["watchdog"], jobs=e["jobs"],
                                workspace_root=str(ws), queue_timeout=QUEUE_TIMEOUT)
            wall = time.monotonic() - t0
            sampler.stop_flag.set()
            sampler.join()
            after_cpu = os.times()
            run_dir = Path(result["run_dir"])
            manifest = load(run_dir / "manifest.json")
            jg = run_dir / "jgproject" / "jg.log"
            cls = classify(result, e["jobs"], plan["limit"], manifest,
                           jg_log_summary(jg.read_text(errors="replace") if jg.is_file() else None))
            after_changed = reads_unchanged(src["path_audit"]["reads"])
            if after_changed:
                cls["problems"].append(f"archived inputs changed during the run: {after_changed[:5]}")
            created = sorted(str(p.relative_to(run_dir)) for p in run_dir.rglob("*")
                             if p.is_file() and "jgproject" not in p.parts)
            row = dict(e, host=socket.getfqdn(), run_id=result["run_id"], outcome=result["outcome"], wall=wall,
                       runner_elapsed=result["elapsed_seconds"], queue=manifest.get("queue_seconds"),
                       drain=result.get("drain_seconds"), manifest_engine_jobs=manifest.get("engine_jobs"),
                       watchdog=manifest.get("watchdog_seconds"), before=room, load_after=loadavg(),
                       runner_identity=ident, run_dir_files=created,
                       observed=dict(sampler.summary(),
                                     children_cpu_seconds=(after_cpu.children_user + after_cpu.children_system)
                                     - (before_cpu.children_user + before_cpu.children_system)),
                       **cls)
            with open(wave / "runs" / f"{e['name']}.json", "x") as f:
                f.write(json.dumps(dict(row, samples=sampler.samples), indent=1, sort_keys=True) + "\n")
            with open(results, "a") as f:
                f.write(json.dumps(row, sort_keys=True) + "\n")
            count += 1
            log(f"{e['name']} {result['outcome']} wall {wall:.1f} "
                + " ".join(f"{p['property'].rsplit('.', 1)[-1]}:{p['status']}@{p['time']}/{p['engine']}"
                           for p in cls["properties"]) + (f" PROBLEMS {cls['problems']}" if cls["problems"] else ""))
            if cls["problems"]:
                raise Stop(f"{e['name']}: {cls['problems']}")
        state = {"state": "complete" if len(done) + count == len(plan["entries"]) else "partial", "ran": count}
    except Stop as stop:
        state = {"state": "stopped", "reason": str(stop), "ran": count}
    state["utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (wave / "status.json").write_text(json.dumps(state, indent=1) + "\n")
    print(json.dumps(state))
    return 0 if state["state"] != "stopped" else 2


def target_key(p):
    return (p.get("property") or "?").rsplit(".", 1)[-1]


def solved_table(rows, widths):
    """First comparison (WIDTH8.md): determined / runs per workload, target and width at the identical limit."""
    cells = {}
    for r in rows:
        for p in r["properties"]:
            c = cells.setdefault((r["workload"], target_key(p)), {}).setdefault(r["jobs"], [0, 0])
            c[0] += bool(p["determined"])
            c[1] += 1
    lines = ["| Workload | Target | " + " | ".join(f"{w} jobs: determined/runs" for w in widths) + " |",
             "|---|---|" + "---|" * len(widths)]
    for (w, t), by in sorted(cells.items()):
        lines.append(f"| {w} | {t} | " + " | ".join(f"{by[j][0]}/{by[j][1]}" if j in by else "-" for j in widths) + " |")
    return lines


def cmd_summarize(args):
    wave = out_area() / args.wave
    plan = load(wave / "plan.json")
    rows = [json.loads(l) for l in (wave / "results.jsonl").read_text().splitlines()]
    widths = plan.get("widths") or sorted(set(plan["order"]))
    lines = [f"# engine-width {args.wave}: L = {plan['limit']} s, widths {widths}, "
             f"{len(rows)}/{len(plan['entries'])} runs", "", "## Determined vs censored at the identical limit", ""]
    lines += solved_table(rows, widths)
    lines += ["", "## Per run: permission (manifest / readback / jg.log max) vs use (jg.log engines and engine jobs "
              "started, mean cores)", "",
              "| Run | Pass | Jobs (manifest/readback/jg.log) | Target | Status | Native s | Engine | min_length | "
              "Wall s | Mean cores | Engines / engine jobs started | Load1 |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        jg = r.get("jg_log") or {}
        width = f"{r['manifest_engine_jobs']}/{(r['readback'].get('start') or {}).get('max_jobs')}/" \
                f"{','.join(jg.get('max_engine_jobs') or ['-'])}"
        for p in r["properties"]:
            lines.append(f"| {r['name']} | {r['pass']} | {width} | {target_key(p)} | {p['status']} | {p['time']} | "
                         f"{p['engine']} | {p['min_length']} | {r['wall']:.1f} | "
                         f"{(r['observed']['mean_cores'] or 0):.2f} | {','.join(jg.get('engines_started') or ['-'])} / "
                         f"{','.join(jg.get('engine_jobs_started') or ['-'])} | "
                         f"{(r['before']['load'] or [None])[0]} |")
    (wave / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def cmd_find_cex(args):
    job = Path(args.job)
    for phase in sorted((job / "phases").glob("consumer-*")):
        try:
            rec = load(phase / "record.json")
        except (OSError, ValueError):
            continue
        verdicts = {k: v.get("verdict") for k, v in (rec.get("targets") or {}).items()}
        if not (rec.get("goal") or rec.get("contracts") or rec.get("local_helpers")) and \
                "abstract_cex_unresolved" in verdicts.values():
            print(json.dumps({"phase": str(phase), "verdicts": verdicts, "run_id": rec["call"].get("run_id")}))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    pr = sub.add_parser("prepare")
    pr.add_argument("--wave", required=True)
    pr.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    pr.add_argument("--order", default=DEFAULT_ORDER)
    pr.add_argument("--workloads")
    pr.add_argument("--extra-consumer")
    ru = sub.add_parser("run")
    ru.add_argument("--wave", required=True)
    ru.add_argument("--max-runs", type=int)
    su = sub.add_parser("summarize")
    su.add_argument("--wave", required=True)
    fc = sub.add_parser("find-cex")
    fc.add_argument("--job", required=True)
    a = p.parse_args(argv)
    return {"check": cmd_check, "prepare": cmd_prepare, "run": cmd_run, "summarize": cmd_summarize,
            "find-cex": cmd_find_cex}[a.cmd](a) or 0


if __name__ == "__main__":
    raise SystemExit(main())
