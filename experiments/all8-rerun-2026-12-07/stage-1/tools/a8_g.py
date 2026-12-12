#!/usr/bin/env python3
"""All-8 rerun, stage 1 (RQ1): BH global cell a8-g-<case>-<d> (shared prefix for M3), nine cases, draws 21..23.

The Stage AE global cell (stage-ae/tools/ae_g.py: Stage U su_g.py over Stage P sp.py over the accepted combined-width
chain) with every Jasper call at 8 engine jobs. The older tools run as byte copies in stage-1/m/ (mirror.py; pinned in
stage-1/tools/pins.json), so they read and write only under all8-rerun-2026-12-07/. In this process only:

  roots     su_g.HERE -> stage-1/tools-global (roster, roots/<case>-<d>); su_g.AREA_PREFIX ->
            artifacts/all8-rerun-20261207/stage-1/global/; sp.CASES -> nine cases, DRAWS -> (21, 22, 23);
            ids rp-g- -> a8-g- (retag of sp.roster_problems, exactly one literal)
  pin       sp.COMMIT -> the all-8 core b5c2476 (branch feat/all8-consumer-width-20261207), sp.WORKTREE ->
            worktrees/all8-rerun-20261207, sp.PEER -> all8-rerun-2026-12-07/client (a clean clone of that commit)
  widths    (the only method change is the width)
            start       serv_hierarchy_native start ... --engine-jobs 8    (job.json engine_jobs 8: every native
                        phase of the job, i.e. the stock Q=H loop and the premise M2 cut query, at 8)
            init        serv_global init ... --consumer-jobs 8 (+ the existing --h-proof-jobs 8): P0, SST, gate,
            child-init  retry at 8 with native readback; flow.json must show consumer_jobs 8 and h_proof_jobs 8
            every stage whose record carries a native call must show engine_jobs 8, else the cell stops
                        (width_binding) at once
            server      longc/longh -> lccw8u.py (BH continuation at 8 + readback), prem.py -> pscw8u.py (premise
                        H queries at 8 + readback), b2_final/pair_final -> bgcl8a8u.py (the unchanged 8-job final,
                        with the long-continuation check bound to 8)
  attrib    replaced by the stage-1 width audit (a8_audit.py): every native run at 8, readback where declared
Everything else is the Stage AE cell's: boundary rf_ram, clock 1800 / 1300 / 1800 / 25, allowance cap 300, helper
rounds as in Stage AE (root + one child batch), prem.py Stage P fix, v2 fork controller, one draw per root.

  python3 -B a8_g.py <verify|check|stage|preflight|run|report> --root add-21 [--host eda-N]
  python3 -B a8_g.py audit --root add-21 [--host eda-N]          # zero Jasper: a8_audit.py on the server cell
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent                              # stage-1/tools
sys.path.insert(0, str(HERE))
import a8guard  # noqa: E402
a8guard.install()

STAGE1 = HERE.parent
ROOT = STAGE1.parent                                                # all8-rerun-2026-12-07
M = STAGE1 / "m"
L = M / "boundary-rfram-2026-12-01"
SU_G = L / "stage-u" / "tools-global" / "su_g.py"
GT = STAGE1 / "tools-global"
SERVER8 = HERE / "server"
AREA_PREFIX = "artifacts/all8-rerun-20261207/stage-1/global/"
CASES = ("add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt")
DRAWS = (21, 22, 23, 24)   # 21 is void (tool fault, 23:19 PST Dec 7; records kept); RQ1 uses 22, 23, 24
COMMIT = "b5c24768abec192d45da6302544593adfd7031ba"
WORKTREE = "worktrees/all8-rerun-20261207"
PEER = (ROOT / "client").resolve()
PROTOCOL = "all8-rerun-2026-12-07/stage-1/PROTOCOL.md"
WIDTH = 8
# u entries: draw 21 (void). v entries (fix of December 7, 23:2x PST): + a8o.py, the root P0 / retry re-read inside
# fixed_retry.Diagnostic.original_stage bound to the root's declared consumer width (finals, BH continuation, premise).
SERVER_A8 = {n: SERVER8 / n for n in ("a8w.py", "retag.py", "lccw8u.py", "pscw8u.py", "bgcl8a8u.py",
                                      "a8o.py", "lccw8v.py", "pscw8v.py", "bgcl8a8v.py")}
FINAL_MAP_A8 = {"b2_final.py": "bgcl8a8v.py", "pair_final.py": "bgcl8a8v.py", "longc.py": "lccw8v.py",
                "longh.py": "lccw8v.py"}
PREM_ENTRY_A8 = "pscw8v.py"
# The client-side cell audit (frozen audit_cell.py, sent over stdin) re-reads the root retry with
# serv_global.connected_checks(...) and no jobs (expects 2). This prefix binds jobs, for the consumer stages of a run
# directory only (p0, sst, gate, retry) and only when the caller gives none, to that run directory's declared
# consumer width (serv_global.run_c_jobs). Not weakened: any other manifest width still fails.
AUDIT_WIDTH_PREFIX = (
    "import pathlib as _a8_pl\n"
    "from civ import serv_global as _a8_sg\n"
    "_a8_base = _a8_sg.connected_checks\n"
    "def _a8_checks(result, manifest, script_path, run_label, seconds=None, jobs=None):\n"
    "    _p = _a8_pl.Path(script_path)\n"
    "    if jobs is None and _p.parent.name in ('p0', 'sst', 'gate', 'retry'):\n"
    "        jobs = _a8_sg.run_c_jobs(_p.resolve().parent.parent)\n"
    "    return _a8_base(result, manifest, script_path, run_label, seconds, jobs)\n"
    "_a8_sg.connected_checks = _a8_checks\n")
ROOT_NAMES = tuple(f"{c}-{d}" for d in DRAWS for c in CASES)
sys.dont_write_bytecode = True


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems():
    """The mirrored files this launcher loads must be the pinned bytes (stage-1/tools/pins.json)."""
    pins = json.loads((HERE / "pins.json").read_text())
    return [f"{n}: sha256 {sha(M / n)[:16]} != pinned {v[:16]}" for n, v in pins["mirror"].items() if sha(M / n) != v]


_p = pin_problems()
if _p:
    raise SystemExit(f"a8_g.py refused: {_p}")
_spec = importlib.util.spec_from_file_location("su_g", SU_G)
su_g = importlib.util.module_from_spec(_spec)
sys.modules["su_g"] = su_g
_spec.loader.exec_module(su_g)
sp, retag = su_g.sp, su_g.retag
_ROSTER_PROBLEMS = sp.roster_problems
_SI_CLASS = sp.si_class
_PREFLIGHT = sp.preflight
STATE = {}


def a8_class(portable, PSCell):
    """sp.si_class (unchanged) with the all-8 stage hook on top."""
    SICell = _SI_CLASS(portable, PSCell)
    lc = portable.lc

    class A8Cell(SICell):
        def __init__(self, args, case, cfg, out):
            super().__init__(args, case, cfg, out)
            r = self.record
            r["portable"]["other_engine_jobs"] = WIDTH                    # descriptive fields of the older layers
            (r.get("combined_width") or {})["other_jobs"] = WIDTH
            r["all8"] = {"protocol": PROTOCOL, "width": WIDTH, "commit": COMMIT, "worktree": WORKTREE,
                         "flags": {"start": ["--engine-jobs", str(WIDTH)],
                                   "init": ["--consumer-jobs", str(WIDTH), "--h-proof-jobs", str(WIDTH)]},
                         "server_map": dict(FINAL_MAP_A8, **{"prem.py": PREM_ENTRY_A8}),
                         "wrapper_sha256": sha(__file__), "server_sha256": {n: sha(p) for n, p in SERVER_A8.items()},
                         "checked_calls": {}}

        def primary_audit(self):
            """role_pair.primary_audit (frozen audit_cell.py under the target pin) with AUDIT_WIDTH_PREFIX after the
            pin prefix, so the root retry re-read binds to the run's declared consumer width."""
            import shlex
            rp = portable.rp
            q = shlex.quote
            script = (rp.shim.prefix(self.target) + AUDIT_WIDTH_PREFIX).encode() + (rp.fc.HERE / "audit_cell.py").read_bytes()
            self.record["all8"]["audit_width_binding"] = {"prefix_sha256": hashlib.sha256(AUDIT_WIDTH_PREFIX.encode()).hexdigest()}
            proc = self.ssh("audit", f"cd {q(str(self.wt))} || exit 97; source {q(str(self.fp / 'cadencerc'))} >/dev/null 2>&1; "
                            f"PYTHONPATH=.:src python3 - {q(str(self.r))}", stdin=script, timeout=self.a.native_ssh_timeout,
                            check=False)[0]
            if proc.returncode != 0:
                raise lc.CellStop("audit_failed", rc=proc.returncode, stderr=proc.stderr.decode(errors="replace")[-2000:])
            return json.loads(proc.stdout)

        def width_check(self, label):
            call = (self.record["stages"].get(label) or {}).get("call") if isinstance(self.record.get("stages"), dict) \
                else None
            if isinstance(call, dict) and "engine_jobs" in call:
                self.record["all8"]["checked_calls"][label] = call.get("engine_jobs")
                if call.get("engine_jobs") != WIDTH:
                    raise lc.CellStop("width_binding", label=label, engine_jobs=call.get("engine_jobs"), expected=WIDTH)

        def stage(self, label, module, args, timeout, stage_dir=None):
            args = [str(a) for a in args]
            if label == "start":
                if "--engine-jobs" in args:
                    raise lc.CellStop("width_binding", label=label, args=args)
                out = super().stage(label, module, args + ["--engine-jobs", str(WIDTH)], timeout, stage_dir)
                job = out if isinstance(out, dict) else {}
                self.record["all8"]["job"] = {"engine_jobs": job.get("engine_jobs")}
                if job.get("engine_jobs") != WIDTH:
                    raise lc.CellStop("width_binding", label=label, job_width=job.get("engine_jobs"), expected=WIDTH)
                return out
            if label in ("init", "child-init"):
                if "--consumer-jobs" in args:
                    raise lc.CellStop("width_binding", label=label, args=args)
                out = super().stage(label, module, args + ["--consumer-jobs", str(WIDTH)], timeout, stage_dir)
                flow = out if isinstance(out, dict) else {}
                self.record["all8"].setdefault("init", {})[label] = {
                    "consumer_jobs": flow.get("consumer_jobs"), "h_proof_jobs": flow.get("h_proof_jobs")}
                if flow.get("consumer_jobs") != WIDTH or flow.get("h_proof_jobs") != WIDTH:
                    raise lc.CellStop("width_binding", label=label, flow=self.record["all8"]["init"][label])
                return out
            out = super().stage(label, module, args, timeout, stage_dir)
            self.width_check(label)
            return out

    return A8Cell


def preflight8(portable, Cell, cfg, out, case):
    """sp.preflight (unchanged: frozen preflight, width feature probe, helps, pscw probes) plus the all-8 probes:
    the core flags exist on the worktree, and the all-8 server entries answer at width 8."""
    result = _PREFLIGHT(portable, Cell, cfg, out, case)
    if result.get("outcome") != "preflight_ok":
        return result
    import shlex
    import subprocess
    q = shlex.quote
    tools = f"{cfg['fp']}/{cfg['server_area']}/tools"
    pre = (f"cd {q(cfg['fp'] + '/' + cfg['worktree'])} && source {q(cfg['fp'] + '/cadencerc')} >/dev/null 2>&1; "
           f"PYTHONPATH=.:src ")
    core = ("import json; from civ import serv_global as g, serv_hierarchy_native as n; "
            "print(json.dumps({'consumer_jobs': list(getattr(g, 'CONSUMER_JOBS', ())), "
            "'job_widths': list(getattr(n, 'JOB_ENGINE_WIDTHS', ())), 'h_proof_jobs': list(g.H_PROOF_JOBS)}))")
    cmds = {"core": pre + f"python3 -B -c {q(core)}",
            "lccw8u_help": pre + f"python3 -B {q(tools + '/lccw8v.py')} --help",
            "bgcl8a8u_help": pre + f"python3 -B {q(tools + '/bgcl8a8v.py')} --help",
            "pscw8u_probe_h": pre + f"python3 -B {q(tools + '/pscw8v.py')} probe --ws {q(cfg['fp'])} --mode h",
            "pscw8u_probe_final": pre + f"python3 -B {q(tools + '/pscw8v.py')} probe --ws {q(cfg['fp'])} --mode final",
            "a8o_import": pre + "python3 -B -c " + q(f"import sys; sys.path.insert(0, {tools!r}); import a8o, fixed_retry; "
                                                     "a8o.bind(fixed_retry); print(fixed_retry.Diagnostic._a8_original_width)")}
    probes = {}
    for k, c in cmds.items():
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30",
                            cfg["host"], "bash -c " + q(c)], capture_output=True, text=True, timeout=600)
        probes[k] = {"rc": r.returncode, "stdout": r.stdout[-3000:], "stderr": r.stderr[-1500:]}
    problems = []
    try:
        got = json.loads(probes["core"]["stdout"])
        if WIDTH not in got["consumer_jobs"] or WIDTH not in got["job_widths"] or WIDTH not in got["h_proof_jobs"]:
            problems.append(f"core lacks width {WIDTH}: {got}")
    except (ValueError, KeyError):
        problems.append("core probe failed")
    if probes["a8o_import"]["rc"] != 0 or probes["a8o_import"]["stdout"].strip() != "True":
        problems.append("a8o_import failed")
    for k in ("lccw8u_help", "bgcl8a8u_help"):
        if probes[k]["rc"] != 0 or not all(c in probes[k]["stdout"] for c in CASES):
            problems.append(f"{k} failed")
    for k, cap in (("pscw8u_probe_h", [300, 300]), ("pscw8u_probe_final", [1800, 1800])):
        try:
            p = json.loads(probes[k]["stdout"])
            if not (probes[k]["rc"] == 0 and p.get("ok") is True and (p.get("final_jobs"), p.get("width_readback"),
                                                                       p.get("final_cap")) == (WIDTH, True, cap)):
                problems.append(f"{k}: {(p.get('final_jobs'), p.get('width_readback'), p.get('final_cap'), p.get('problems'))}")
        except ValueError:
            problems.append(f"{k}: no JSON ({probes[k]['stderr'][-300:]})")
    result["all8_preflight"] = {"probes": probes, "problems": problems, "ok": not problems}
    if problems:
        result["outcome"] = "preflight_all8_failed"
    pre_file = sorted(out.glob("preflight-*.json"))[-1]           # sp.preflight's own record: re-written below
    data = json.loads(pre_file.read_text())
    data.update(all8_preflight=result["all8_preflight"], outcome=result["outcome"])
    pre_file.write_text(json.dumps(data, indent=1, sort_keys=True, default=str) + "\n")
    return result


def marker(root):
    m = GT / "roots" / root / "a8-wrapper.json"
    if not m.exists():
        with m.open("x") as f:
            f.write(json.dumps({"wrapper": "all8-rerun-2026-12-07/stage-1/tools/a8_g.py", "wrapper_sha256": sha(__file__),
                                "pins_sha256": sha(HERE / "pins.json"), "roster_sha256": sha(GT / "roster.json"),
                                "server_sha256": {n: sha(x) for n, x in {**su_g.SERVER_U, **SERVER_A8}.items()},
                                "client_tables": su_g.STATE.get("tables"), "prem_tool_map": su_g.STATE.get("tool_map"),
                                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                               indent=1, sort_keys=True) + "\n")


def bind_a8():
    su_g.HERE = GT
    su_g.AREA_PREFIX = AREA_PREFIX
    su_g.SERVER_U = dict(su_g.SERVER_U, **SERVER_A8)
    su_g.FINAL_MAP_U = dict(FINAL_MAP_A8)
    su_g.PREM_ENTRY_U = PREM_ENTRY_A8
    su_g.bind_u()                                                   # Stage U binding, unchanged code
    sp.CASES, sp.DRAWS, sp.ROOT_NAMES = CASES, DRAWS, ROOT_NAMES
    sp.roster_problems = retag.retag(_ROSTER_PROBLEMS, [('f"rp-g-', 'f"a8-g-', 1)])
    sp.COMMIT, sp.WORKTREE, sp.PEER = COMMIT, WORKTREE, PEER
    sp.WIDTHS = {k: WIDTH for k in sp.WIDTHS}                       # recorded in stage_l.widths
    sp.ps.WIDTHS = {k: WIDTH for k in sp.ps.WIDTHS}                 # recorded in prospective_siblings.widths
    sp.si_class = a8_class
    sp.preflight = preflight8
    su_g.marker = marker
    claim_u = sp.claim

    def claim_a8(root, record):
        record = dict(record, stage_all8={"protocol": PROTOCOL, "wrapper_sha256": sha(__file__), "draws": list(DRAWS),
                                          "cases": list(CASES), "commit": COMMIT, "width": WIDTH})
        claim_u(root, record)
    sp.claim = claim_a8
    # sp.report -> cw.infrastructure requires attribution.json (the combined-width attribution, not run here); the
    # all-8 width audit (audit-all8.json, written by `audit` before `report`) takes its place, with the same ok rule.
    sp.cw.infrastructure = retag.retag(sp.cw.infrastructure, [('"attribution.json"', '"audit-all8.json"', 2),
                                                              ("width attribution missing or failed",
                                                               "all-8 width audit missing or failed", 1)])
    if (sp.HERE, sp.ROSTER, sp.ROOTS) != (GT, GT / "roster.json", GT / "roots") or sp.AREA_PREFIX != AREA_PREFIX \
            or sp.bind.__defaults__[1] != GT / "roots" or sp.FINAL_MAP != FINAL_MAP_A8:
        raise SystemExit("a8_g.py: binding did not take")


def server_cell(root):
    e = sp.load_json(GT / "roster.json")["cells"][root]
    cfg = sp.load_json(GT / e["config"])
    return f"{cfg['fp']}/{e['server_area']}/{e['cell']}", cfg


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = su_g.problems()
    if p:
        print(json.dumps({"refused": p}, indent=1))
        return 2
    bind_a8()
    root = argv[argv.index("--root") + 1] if "--root" in argv[:-1] else None
    if root not in ROOT_NAMES:
        print(json.dumps({"refused": [f"--root must be one of {list(ROOT_NAMES)}"]}, indent=1))
        return 2
    if argv and argv[0] in ("audit", "attrib"):
        import a8_audit
        host = argv[argv.index("--host") + 1] if "--host" in argv[:-1] else "eda-2"
        cell, _ = server_cell(root)
        out = a8_audit.audit([cell], host)
        local = GT / "roots" / root / "client" / "cells" / f"a8-g-{root}"
        if local.is_dir() and not (local / "audit-all8.json").exists():
            (local / "audit-all8.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
        print(json.dumps({k: out[k] for k in ("ok", "counts", "problems")}, indent=1, sort_keys=True))
        return 0 if out["ok"] else 2
    rc = sp.main(argv)
    if su_g.STATE and argv and argv[0] in ("check", "stage", "preflight"):
        marker(root)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
