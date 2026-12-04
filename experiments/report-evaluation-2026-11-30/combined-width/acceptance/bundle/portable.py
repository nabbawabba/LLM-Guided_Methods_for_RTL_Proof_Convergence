#!/usr/bin/env python3
"""Portable BH/M2 global case: the measured fresh-companion controller (frozen/, byte-identical historical files),
rebound only by one config file. Nothing outside this bundle is imported.

  python3 -B portable.py check     --config C --outputs O                 # local only: manifest, config, plan
  python3 -B portable.py stage     --config C --outputs O                 # copy server tools, sha256 both ends
  python3 -B portable.py preflight --config C --outputs O                 # zero Jasper, zero model
  python3 -B portable.py run       --config C --outputs O --case sw --cell sw-s2-1     # ONE draw, never rerolled
  python3 -B portable.py attrib    --config C --outputs O --cell sw-s2-1  # zero-Jasper width attribution

Policy (the controller's own, unchanged): P0 -> SST2 -> one fresh tool-free Opus 5.5 high H turn (<= 2 H) -> hard
witness gate -> 60 s direct screens -> 60 s retry -> ONE SST3 child batch resuming the case session -> symmetric
BH/M2 fork only on a naturally pending eligible H (one timed grant per H: BH direct continuation, M2 natural Q=H
loop with its first query at A) -> connected final per branch at L = min(300, floor(remaining - 25)); 900 s case,
650 s learning; stock strengthen request. The job is pinned natively to the case's role target (TARGET_MAP), so the
remaining-target switch never applies. Engine jobs: 2 for every stage; h_proof_jobs 8 widens ONLY the root and child
direct-H screens (`init --h-proof-jobs 8`), fail-closed on each init record and direct receipt.
Every server path is <fp>/<worktree>, <fp>/<server_area>/tools or <fp>/<server_area>/<cell>; every local output is
under --outputs. Remote shell words are shlex-quoted (frozen transport); file copies use scp's SFTP mode (-s), so
paths with spaces work.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys
import time

BUNDLE = Path(__file__).resolve().parent
FROZEN = BUNDLE / "frozen"
sys.dont_write_bytecode = True
sys.path[:0] = [str(BUNDLE / "server"), str(FROZEN / "mechanism-iteration-2026-11-30" / "fresh-companion")]
import portcfg  # noqa: E402
import cf_cell as cf  # noqa: E402  (frozen; imports the frozen chain by relative paths inside frozen/)

mg, b2, rp, fb, lc = cf.mg, cf.b2, cf.rp, cf.fb, cf.lc
CASES = tuple(sorted(rp.TARGET_MAP))
HELPERS = ("portcfg.py", "lcpc.py", "bgpc.py")
SERVER_CONFIG = "portable.json"
MAP = {"b2_final.py": "bgpc.py", "longc.py": "lcpc.py", "pair_final.py": "bgpc.py", "longh.py": "lcpc.py"}
H_PROOF = re.compile(r"(child-)?h-proof-.+")
CELL_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
DEFAULT_JOBS = 2


# --- local configuration, outputs and bundle identity ---------------------------------------------------
def load_config(path):
    cfg = portcfg.load(path, portcfg.CLIENT_KEYS)
    if not (Path(cfg["peer"]) / "src" / "civ" / "measured_claude_provider.py").is_file():
        raise SystemExit(f"config peer {cfg['peer']}: not a source checkout (src/civ/measured_claude_provider.py)")
    if not (os.path.isfile(cfg["claude"]) and os.access(cfg["claude"], os.X_OK)):
        raise SystemExit(f"config claude {cfg['claude']}: not an executable file")
    return cfg


def outputs(path, cfg):
    out = Path(path)
    if not out.is_absolute():
        raise SystemExit("--outputs must be an absolute local directory")
    (out / "cells").mkdir(parents=True, exist_ok=True)
    (out / "server").mkdir(exist_ok=True)
    data, target = portcfg.server_bytes(cfg), out / "server" / SERVER_CONFIG
    if target.exists() and target.read_bytes() != data:
        raise SystemExit(f"{target} binds another configuration: use a separate --outputs per configuration")
    if not target.exists():
        target.write_bytes(data)
    return out


def manifest_problems(bundle=BUNDLE):
    path = bundle / "MANIFEST.json"
    if not path.is_file():
        return ["no MANIFEST.json (an unbuilt template, not a bundle)"]
    manifest = json.loads(path.read_bytes())
    present = sorted(p.relative_to(bundle).as_posix() for p in bundle.rglob("*")
                     if (p.is_file() or p.is_symlink()) and "__pycache__" not in p.parts and p != path)
    problems = sorted(set(present) ^ set(manifest))
    return problems + [r for r in manifest if r in present and lc.sha256_file(bundle / r) != manifest[r]]


def manifest_sha():
    path = BUNDLE / "MANIFEST.json"
    return lc.sha256_file(path) if path.is_file() else None


def tools(out):
    """Every staged server file, by the name it has on the server; all inside this bundle or the outputs."""
    t = dict(cf.TOOLS, **{n: BUNDLE / "server" / n for n in HELPERS}, **{SERVER_CONFIG: out / "server" / SERVER_CONFIG})
    outside = [n for n, p in cf.TOOLS.items() if not Path(p).resolve().is_relative_to(FROZEN.resolve())]
    if outside:
        raise SystemExit(f"historical tools resolve outside frozen/: {outside}")
    return t


def build_args(cfg, case, cell, out):
    if case not in CASES:
        raise SystemExit(f"case must be one of {CASES}")
    if not CELL_ID.fullmatch(cell) or cell in ("tools",) or cell.startswith("preflight"):
        raise SystemExit("cell: lower-case letters, digits, - and _ (not tools / preflight*)")
    a = mg.build_args(cfg["host"], case, f"mg-{case}", str(out / "cells"))
    a.cell, a.fp, a.worktree, a.commit = cell, cfg["fp"], cfg["worktree"], cfg["commit"]
    a.peer, a.server_area, a.claude = cfg["peer"], cfg["server_area"], cfg["claude"]
    return a


# --- the cell -------------------------------------------------------------------------------------------
class PortableCell(cf.CFCell):
    def __init__(self, args, case, cfg, out):
        super().__init__(args, case)
        self.cfg, self.tool_files = cfg, tools(out)
        self.h_jobs = cfg["h_proof_jobs"]
        self.jobs = None if self.h_jobs == DEFAULT_JOBS else self.h_jobs       # None: flag absent (historical)
        self.tools = PurePosixPath(cfg["fp"]) / cfg["server_area"] / "tools"
        self.record["role_study"].update(
            protocol="portable-case/global bundle (frozen fresh-companion controller)", h_proof_engine_jobs=self.h_jobs,
            source={"worktree": args.worktree, "commit": args.commit, "driving": f"native --driving-property {self.target}"})
        self.record["companion"].update(switch_rule=f"disabled: a pinned job drives only {self.target}")
        self.record["portable"] = {"config": dict(cfg), "bundle_manifest_sha256": manifest_sha(),
                                   "h_proof_engine_jobs": self.h_jobs, "other_engine_jobs": DEFAULT_JOBS,
                                   "init": {}, "direct": {}}

    def check_tools(self):
        saved = dict(fb.TOOLS)
        fb.TOOLS.clear()
        fb.TOOLS.update(self.tool_files)
        try:
            fb.FreshCell.check_tools(self)
        finally:
            fb.TOOLS.clear()
            fb.TOOLS.update(saved)

    def tool_call(self, label, args, timeout, tool="b2_final.py"):
        return rp.PairCell.tool_call(self, label, args, timeout, MAP.get(tool, tool))

    def audit_call(self, label, args, tool):
        return rp.PairCell.audit_call(self, label, args, MAP.get(tool, tool))

    def decide(self, at, outcomes):
        self.record["companion"]["decisions"].append(
            {"at": at, "t": self.now(), "target_before": self.target, "outcomes": dict(outcomes),
             "decision": f"keep (pinned {self.target} job: no switch)"})
        self.save()

    def stage(self, label, module, args, timeout, stage_dir=None):
        if label == "start":
            return b2.B2Cell.stage(self, label, module, list(args) + ["--driving-property", self.target],
                                   timeout, stage_dir)
        if label in ("init", "child-init"):
            if "--h-proof-jobs" in [str(a) for a in args]:
                raise lc.CellStop("width_binding", label=label, args=[str(a) for a in args])
            args = list(args) + (["--h-proof-jobs", str(self.jobs)] if self.jobs else [])
            out = super().stage(label, module, args, timeout, stage_dir)
            flow = out if isinstance(out, dict) else {}
            self.record["portable"]["init"][label] = {"out": flow.get("out"), "h_proof_jobs": flow.get("h_proof_jobs")}
            if "out" not in flow or flow.get("h_proof_jobs") != self.jobs or (self.jobs is None and "h_proof_jobs" in flow):
                raise lc.CellStop("width_binding", label=label, flow_width=flow.get("h_proof_jobs"), expected=self.jobs)
            return out
        if H_PROOF.fullmatch(label):
            out = super().stage(label, module, args, timeout, stage_dir)
            call = (self.record["stages"].get(label) or {}).get("call") or {}
            self.record["portable"]["direct"][label] = {
                "run_id": call.get("run_id"), "engine_jobs": call.get("engine_jobs"), "clean": call.get("clean"),
                "verdict": (out or {}).get("verdict"), "wall_including_queue": call.get("elapsed_seconds_including_queue"),
                "queue_seconds": call.get("queue_seconds")}
            if call.get("engine_jobs") != self.h_jobs or call.get("clean") is not True:
                raise lc.CellStop("width_binding", label=label, call=call, expected=self.h_jobs)
            return out
        return super().stage(label, module, args, timeout, stage_dir)

    # The frozen launch_cell transport with ONE change: scp in SFTP mode (-s), so paths with spaces are literal.
    def fetch(self, label, remote_path, local_path):
        self.seq += 1
        started = time.monotonic()
        proc = subprocess.run(["scp", "-s", "-q", "-o", "BatchMode=yes", f"{self.a.host}:{remote_path}", str(local_path)],
                              capture_output=True)
        self.telemetry({"kind": "scp_get", "label": label, "rc": proc.returncode, "wall": time.monotonic() - started})
        if proc.returncode != 0:
            raise lc.CellStop("transport_failed", step=label, stderr=proc.stderr.decode(errors="replace")[-2000:])

    def stage_up(self, label, local_dir, remote_dir):
        self.ssh(f"mkdir-{label}", f"mkdir -p {shlex.quote(str(PurePosixPath(remote_dir).parent))}")
        self.seq += 1
        started = time.monotonic()
        proc = subprocess.run(["scp", "-s", "-q", "-r", "-o", "BatchMode=yes", str(local_dir), f"{self.a.host}:{remote_dir}"],
                              capture_output=True)
        self.telemetry({"kind": "scp_put", "label": label, "rc": proc.returncode, "wall": time.monotonic() - started})
        if proc.returncode != 0:
            raise lc.CellStop("transport_failed", step=label, stderr=proc.stderr.decode(errors="replace")[-2000:])
        local = {"": lc.sha256_file(local_dir)} if Path(local_dir).is_file() else lc.sha256_tree(local_dir)
        q = shlex.quote(str(remote_dir))
        listing = (f"if [ -f {q} ]; then sha256sum {q} | cut -d' ' -f1; else cd {q} && "
                   f"find . -type f -print0 | xargs -0 sha256sum; fi")
        out = self.ssh(f"sha-{label}", listing)[0].stdout.decode()
        if Path(local_dir).is_file():
            remote = {"": out.strip()}
        else:
            remote = {line.split(None, 1)[1].strip()[2:]: line.split(None, 1)[0] for line in out.splitlines() if line}
        if remote != local:
            raise lc.CellStop("staging_mismatch", step=label, local=len(local), remote=len(remote))

    # zero-Jasper, zero-model: the frozen preflight (tools sha, SST-depth probe, HEAD/clean, peer equality,
    # capability probe, fresh server dir) plus the width feature probe and the staged helpers' own --help.
    def zero_preflight(self):
        self.local.mkdir(parents=True, exist_ok=False)
        self.save()
        try:
            self.preflight()
            q = shlex.quote
            probe = ("import json\nfrom civ import serv_global as g, serv_hierarchy_native as n\n"
                     "print(json.dumps({'h_proof_jobs': list(getattr(g, 'H_PROOF_JOBS', ())),"
                     " 'direct_jobs': list(getattr(n, 'DIRECT_JOBS', ()))}))\n")
            got = json.loads(self.ssh("preflight-width", f"cd {q(str(self.wt))} && PYTHONPATH=.:src python3 -B -",
                                      stdin=probe.encode())[0].stdout)
            self.record["portable"]["width_feature"] = got
            if self.h_jobs not in got["h_proof_jobs"] or self.h_jobs not in got["direct_jobs"]:
                raise lc.CellStop("preflight_width_unsupported", server=got, requested=self.h_jobs)
            for tool in ("lcpc.py", "bgpc.py"):
                rc, _, err, _, _ = self.remote(f"help-{tool}", f"python3 -B {q(str(self.tools / tool))} --help", 120)
                if rc != 0:
                    raise lc.CellStop("preflight_helper_failed", tool=tool, stderr=err[-1500:])
            self.record["outcome"] = "preflight_ok"
        except lc.CellStop as stop:
            self.record.update(outcome=stop.outcome, stop=dict(stop.details, outcome=stop.outcome))
        self.save()
        return self.record


# --- commands -----------------------------------------------------------------------------------------
def ssh(host, command, stdin=None):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, "bash -c " + shlex.quote(command)],
                          input=stdin, capture_output=True)


def stage(cfg, out):
    """Copy every server file flat into <fp>/<server_area>/tools; sha256 equal on both ends; never overwrite."""
    t = tools(out)
    remote_dir = f"{cfg['fp']}/{cfg['server_area']}/tools"
    local = {n: lc.sha256_file(p) for n, p in t.items()}
    q = shlex.quote

    def remote_sha():
        names = " ".join(q(n) for n in sorted(local))
        rows = [line.split(None, 1) for line in ssh(cfg["host"], f"mkdir -p {q(remote_dir)} && cd {q(remote_dir)} && "
                                                                 f"sha256sum {names} 2>/dev/null; true").stdout.decode().splitlines()]
        return {r[1].strip(): r[0] for r in rows if len(r) == 2}
    remote = remote_sha()
    differ = sorted(n for n in remote if remote[n] != local[n])
    if differ:
        raise SystemExit(f"{remote_dir} already holds other bytes for {differ}: use a fresh server_area")
    for name in sorted(set(local) - set(remote)):
        if subprocess.run(["scp", "-s", "-q", "-o", "BatchMode=yes", str(t[name]), f"{cfg['host']}:{remote_dir}/{name}"]).returncode:
            raise SystemExit(f"scp {name} failed")
    remote = remote_sha()
    if remote != local:
        raise SystemExit(f"staged hashes differ: {sorted(n for n in local if remote.get(n) != local[n])}")
    return {"tools_dir": remote_dir, "sha256": local}


def attrib(cfg, out, cell):
    rec_path, target = out / "cells" / cell / "cell.json", out / "cells" / cell / "attribution.json"
    rec = json.loads(rec_path.read_bytes())
    if target.exists():
        raise SystemExit(f"{target} exists: attribution is kept, not redone")
    if rec.get("server_cell") != f"{cfg['fp']}/{cfg['server_area']}/{cell}":
        raise SystemExit("the local record's server cell is not this configuration's")
    script = (BUNDLE / "server" / "attrib.py").read_bytes()
    q = shlex.quote
    p = ssh(cfg["host"], f"cd {q(cfg['fp'] + '/' + cfg['worktree'])} && source {q(cfg['fp'] + '/cadencerc')} >/dev/null 2>&1; "
                         f"PYTHONPATH=.:src python3 -B - --ws {q(cfg['fp'])} --server-cell {q(rec['server_cell'])} "
                         f"--h-proof-jobs {cfg['h_proof_jobs']}", stdin=script)
    try:
        report = json.loads(p.stdout)
    except ValueError:
        report = {"ok": False, "problems": [f"unreadable attribution (rc {p.returncode})"],
                  "stderr": p.stderr.decode(errors="replace")[-2000:]}
    report["attrib_sha256"] = hashlib.sha256(script).hexdigest()
    with open(target, "x") as f:
        f.write(json.dumps(report, indent=1, sort_keys=True) + "\n")
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("cmd", choices=("check", "stage", "preflight", "run", "attrib"))
    p.add_argument("--config", required=True, type=Path)
    p.add_argument("--outputs", required=True, type=Path)
    p.add_argument("--case", choices=CASES)
    p.add_argument("--cell")
    a = p.parse_args(argv)
    problems = manifest_problems()
    if problems:
        raise SystemExit(f"bundle manifest check failed: {problems[:20]}")
    cfg = load_config(a.config)
    out = outputs(a.outputs, cfg)
    if a.cmd == "check":
        sample = build_args(cfg, "sw", "plan-only", out)
        cell = PortableCell(sample, "sw", cfg, out)
        result = {"bundle_manifest_sha256": manifest_sha(), "server_config": portcfg.server_view(cfg),
                  "worktree": str(cell.wt), "tools_dir": str(cell.tools), "server_cell_example": str(cell.r),
                  "local_cell_example": str(cell.local), "peer": str(cell.peer), "claude": sample.claude,
                  "tools": {n: lc.sha256_file(x) for n, x in sorted(tools(out).items())},
                  "h_proof_engine_jobs": cfg["h_proof_jobs"], "other_engine_jobs": DEFAULT_JOBS}
    elif a.cmd == "stage":
        result = stage(cfg, out)
    elif a.cmd == "preflight":
        name = "preflight-" + time.strftime("%Y%m%dt%H%M%S", time.gmtime())
        args = build_args(cfg, "sw", "plan-only", out)
        args.cell = name
        result = PortableCell(args, "sw", cfg, out).zero_preflight()
        result = {k: result.get(k) for k in ("cell", "server_cell", "outcome", "stop", "server_head", "capabilities",
                                             "peer_files_checked", "portable")}
    elif a.cmd == "run":
        if not (a.case and a.cell):
            raise SystemExit("run needs --case and --cell")
        if (out / "cells" / a.cell).exists():
            raise SystemExit(f"{out / 'cells' / a.cell} exists: one draw per cell, no rerun")
        record = PortableCell(build_args(cfg, a.case, a.cell, out), a.case, cfg, out).run()
        result = {k: record.get(k) for k in ("cell", "case", "portable", "outcome", "pair", "b2", "h_continuation",
                                              "wall", "audit_ok", "audit_failures", "stop")}
    else:
        if not a.cell:
            raise SystemExit("attrib needs --cell")
        result = attrib(cfg, out, a.cell)
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0 if a.cmd != "attrib" or result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
