#!/usr/bin/env python3
"""Stage AE M2-con side for the nine cases, draw 5, plus the two new parts of a Stage AE cell. stage-p/tools/rp_con.py
and rp_m2c2.py are imported UNCHANGED (sha256 pinned, stage-ae/tools/pins.json), in the stage-u su_con.py pattern; the
Stage U case table comes from stage-u/tools/ru_local.widen() (unchanged). In this process only:

  ids       rp-c- -> ae-c- (cell_id; its default draw 1 -> 5), rp-g- -> ae-g- (global_paths), rp-m2c- -> ae-m2c-
            (Waiter.__init__, final_check, audit), plan_check's expected rp-c-<case>-1 -> ae-c-<case>-5; each
            re-compiled from its own source with exactly those literals replaced (stage-u retag.py; counts checked);
  areas     local stage-ae/{con, m2c, tools-global}; server artifacts/boundary-rfram-20261201/stage-ae/con/{cells,
            finals-m2c, imports, tools}; DRAWS -> (5,); PROTOCOL -> Stage AE;
  records   learner record `stage_ae` block; the m2c record directory gets stage-ae.json beside waiter.json.
Unchanged by reference: learner = the stock BC contract loop through ri_local (pin 1b2a138, 1800/1300/25, 8 jobs,
turn cap 2, no final); the v2 real-time waiter; lfs_l.py cut final at 8 with the full remaining clock; imports rule;
alignment; credit; audit; rl_attrib.

New in Stage AE (no model call in either):
  reprove   ae-r-<case>-5: one ssh to ae_server.py reprove on the chosen host (the seeded cell's own re-proof of the
            reused rf_ram_if set, in this case's own provider scope; about 70 s for 10 laws). Started by the
            dispatcher beside the learner. Local record stage-ae/reprove/cells/<id>/reprove.json.
  m2c       the v2 waiter (Waiter2AE) with ONE addition: when it issues the M2 cut final (the lfs_l.py run ssh), it
            starts the third final ae-if-<case>-5 at that same moment (ae_third.Third, a thread of this process):
            wait for this cell's reprove record; wait for the M2 final's own cut/script.tcl; build the rf_ram_if
            script with Stage AD's code (ae_server.py build3); launch it detached on a third host; wait; collect.
            The M2 final and everything the waiter records are unchanged. Record m2c/cells/<m2c id>/third.json.

  python3 -B ae_con.py stage       --host eda-N
  python3 -B ae_con.py plan-check  --case add
  python3 -B ae_con.py preflight   --case add --draw 5 --host eda-N
  python3 -B ae_con.py learn       --case add --draw 5 --host eda-N          (model calls: the BC contract learner)
  python3 -B ae_con.py m2c         --case add --draw 5 --host eda-M [--allow-same-host]   (no model)
  python3 -B ae_con.py reprove     --case add --draw 5 --host eda-K          (no model; Jasper: the seed proofs)
  python3 -B ae_con.py final-check --case add --draw 5
  python3 -B ae_con.py audit       --case add --draw 5 [--host eda-N]
"""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import sys
import time

TOOLS = Path(__file__).resolve().parent                            # stage-ae/tools
STAGE = TOOLS.parent
L = STAGE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))
sys.path.insert(1, str(L / "stage-u" / "tools"))
sys.path.insert(2, str(L / "stage-p" / "tools"))
PINNED = ("stage-p/tools/rp_con.py", "stage-p/tools/rp_m2c2.py", "stage-u/tools/ru_local.py",
          "stage-u/tools/retag.py", "stage-i/tools/ri_local.py")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pin_problems(names=PINNED):
    pins = json.loads((TOOLS / "pins.json").read_text())
    return [f"{n}: sha256 {sha(L / n)[:16]} != pinned {pins.get(n, '')[:16]}" for n in names if sha(L / n) != pins.get(n)]


_p = pin_problems()
if _p:
    raise SystemExit(f"ae_con.py refused: {_p}")
import retag  # noqa: E402
import ru_local  # noqa: E402
import rp_con  # noqa: E402
import rp_m2c2  # noqa: E402
import ae_third  # noqa: E402

AREA = "artifacts/boundary-rfram-20261201/stage-ae/con"
AE = "artifacts/boundary-rfram-20261201/stage-ae"
PROTOCOL = "boundary-rfram-2026-12-01/stage-ae/PROTOCOL-DRAFT.md"
CASES = ("add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt")
DRAW = 5
DRAWS = (DRAW,)
REPROVE = STAGE / "reprove" / "cells"
BOUND = {}


def ids(case, draw=DRAW):
    return {"global": f"ae-g-{case}-{draw}", "learner": f"ae-c-{case}-{draw}", "m2c": f"ae-m2c-{case}-{draw}",
            "reprove": f"ae-r-{case}-{draw}", "third": f"ae-if-{case}-{draw}"}


class LearnDriverAE(rp_con.LearnDriver):
    def __init__(self, a, lc, label, width, driver):
        super().__init__(a, lc, label, width, driver)
        self.record["stage_ae"] = {"protocol": PROTOCOL, "arm": "M2-con learner (real time), Stage AE cell",
                                   "wrapper_sha256": sha(__file__), "rp_con_sha256": sha(rp_con.__file__),
                                   "server_area": AREA, "draw": DRAW, "case_table_added": dict(ru_local.NEW),
                                   "note": "record.stage_m is rp_con's own block (its 'stage' field reads P)"}


class Waiter2AE(rp_m2c2.Waiter2):
    """The v2 waiter, unchanged, plus the third final started at the M2 final's dispatch (ae_third.Third)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.verified_raw = None
        self.third = ae_third.Third(self, self.case, self.draw, ids(self.case, self.draw), STAGE, AE, REPROVE)

    def log(self, **row):
        with self.third.lock:
            if row.get("event") == "claimed":
                with (self.rec_dir / "stage-ae.json").open("x") as f:
                    f.write(json.dumps({"protocol": PROTOCOL, "wrapper_sha256": sha(__file__),
                                        "ae_third_sha256": sha(ae_third.__file__),
                                        "rp_con_sha256": sha(rp_con.__file__), "rp_m2c2_sha256": sha(rp_m2c2.__file__),
                                        "retag_sha256": sha(L / "stage-u" / "tools" / "retag.py"), "server_area": AREA,
                                        "case_table_added": dict(ru_local.NEW), "ids": ids(self.case, self.draw)},
                                       indent=1, sort_keys=True) + "\n")
            super().log(**row)

    def routed(self, host, cmd, stdin=None, timeout=300):
        if self.verified_raw is None and f"/{AREA}/tools/rl_imports.py " in cmd:
            out = super().routed(host, cmd, stdin=stdin, timeout=timeout)
            self.verified_raw = out.get("stdout")                # the very verification the M2 final's spec passed
            return out
        if f"/{AREA}/tools/lfs_l.py" in cmd and " run " in cmd and "--imports-spec" in cmd and not self.third.started:
            self.third.start(cmd)                                # the same dispatch moment as the M2 final
        return super().routed(host, cmd, stdin=stdin, timeout=timeout)


def bind():
    if BOUND:
        return
    ru_local.widen()
    rp_con.CON, rp_con.M2C, rp_con.GT = STAGE / "con", STAGE / "m2c", STAGE / "tools-global"
    rp_con.AREA = AREA
    rp_con.PIN = dict(rp_con.PIN, area=AREA)
    rp_con.FINALS_M2C = AREA + "/finals-m2c"
    rp_con.DRAWS = DRAWS
    rp_con.PROTOCOL = PROTOCOL
    rp_con.LearnDriver = LearnDriverAE
    rp_con.cell_id = retag.retag(rp_con.cell_id, [('rp-c-', 'ae-c-', 2), ('draw=1):', 'draw=5):', 1)])
    rp_con.global_paths = retag.retag(rp_con.global_paths, [('f"rp-g-', 'f"ae-g-', 1)])
    rp_con.final_check = retag.retag(rp_con.final_check, [('f"rp-m2c-', 'f"ae-m2c-', 2)])
    rp_con.audit = retag.retag(rp_con.audit, [('f"rp-m2c-', 'f"ae-m2c-', 1)])
    rp_con.plan_check = retag.retag(rp_con.plan_check, [('f"rp-c-{case}-1"', 'f"ae-c-{case}-5"', 1)])
    rp_con.Waiter.__init__ = retag.retag(rp_con.Waiter.__init__, [('f"rp-m2c-', 'f"ae-m2c-', 1)])
    if set(rp_con.ri.DRIVER) != set(CASES):
        raise SystemExit(f"case table {sorted(rp_con.ri.DRIVER)} is not the nine cases")
    BOUND["ok"] = True


def m2c(case, draw, host, allow_same_host=False):
    rp_con.rebind()
    rp_con.fwl.fwpin.require()
    if None in {rp_con.sha(p) for p in rp_con.STAGED.values()}:
        raise SystemExit("staged tool missing")
    w = Waiter2AE(case, draw, host, allow_same_host)
    out = w.run()
    w.third.finish(out)                                          # joins the third final, or records why it never ran
    out["third"] = w.third.summary()
    return out


def reprove(case, draw, host):
    """ae-r-<case>-<draw>: one ssh; exclusive local record. Zero model calls; Jasper: the seed provider phases."""
    rid = ids(case, draw)["reprove"]
    d = REPROVE / rid
    d.parent.mkdir(parents=True, exist_ok=True)
    d.mkdir()                                                    # exclusive: never rerun
    q = shlex.quote
    ws = rp_con.fwl.WS
    cmd = (f"cd {q(ws + '/worktrees/rfram-stagex-2081ff8')} && source {q(ws + '/cadencerc')} >/dev/null 2>&1; "
           f"python3 -B {q(ws + '/' + AE + '/tools/ae_server.py')} reprove --cell {rid} --case {case}")
    rec = {"cell": rid, "case": case, "draw": draw, "host": host, "command": cmd, "protocol": PROTOCOL,
           "start_utc": rp_con.utc_now(), "start_epoch": time.time(), "wrapper_sha256": sha(__file__)}
    (d / "started.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    span = rp_con.ssh(host, cmd, timeout=1800)
    rec.update(end_utc=rp_con.utc_now(), end_epoch=time.time(), ssh_seconds=span["seconds"],
               returncode=span["returncode"], timed_out=span["timed_out"], stderr_tail=span["stderr"][-1500:])
    try:
        rec["server"] = json.loads(span["stdout"])
    except ValueError:
        rec["server"] = None
        rec["stdout_tail"] = span["stdout"][-1500:]
    srv = rec["server"] or {}
    rec["valid"] = bool(srv.get("valid")) and span["returncode"] == 0
    rec["admitted"] = [a["name"] for a in srv.get("admitted", [])]
    rec["server_record"] = f"{ws}/{AE}/reprove/{rid}/reprove.json"
    with (d / "reprove.json").open("x") as f:
        f.write(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    return {k: rec.get(k) for k in ("cell", "valid", "admitted", "ssh_seconds", "returncode")} | \
        {"dropped": srv.get("dropped"), "problems": srv.get("problems")}


def stage(host):
    """rp_con.stage (learner tools to <AREA>/tools) plus the Stage AE server tools to <AE>/tools (mode 444/555,
    sha256 both ends, refuses a differing existing file)."""
    rp_con.rebind()
    out = {"con": rp_con.stage(host)}
    q = shlex.quote
    dest = f"{rp_con.fwl.WS}/{AE}/tools"
    files = {"ae_server.py": TOOLS / "server" / "ae_server.py", "aecall.sh": TOOLS / "server" / "aecall.sh"}
    have = rp_con.ssh(host, f"mkdir -p {q(dest)} {q(rp_con.fwl.WS + '/' + AE + '/logs')} && cd {q(dest)} && "
                            f"sha256sum * 2>/dev/null || true")
    remote = {l.split()[1]: l.split()[0] for l in have["stdout"].splitlines() if len(l.split()) == 2}
    res = {"dest": dest, "copied": [], "same": [], "refused": []}
    for n, p in files.items():
        if n in remote:
            (res["same"] if remote[n] == sha(p) else res["refused"]).append(n)
            continue
        mode = "555" if n.endswith(".sh") else "444"
        up = rp_con.ssh(host, f"cd {q(dest)} && set -o noclobber && cat > {q(n)} && chmod {mode} {q(n)}",
                        stdin=p.read_text())
        (res["copied"] if up["returncode"] == 0 else res["refused"]).append(n)
    again = rp_con.ssh(host, f"cd {q(dest)} && sha256sum *")
    remote = {l.split()[1]: l.split()[0] for l in again["stdout"].splitlines() if len(l.split()) == 2}
    res["mismatch"] = sorted(n for n, p in files.items() if remote.get(n) != sha(p))
    res["ok"] = not res["refused"] and not res["mismatch"]
    out["ae"] = res
    out["ok"] = out["con"]["ok"] and res["ok"]
    return out


def main(argv=None):
    bind()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stage")
    s.add_argument("--host", required=True)
    for name in ("plan-check", "preflight", "learn", "m2c", "reprove", "final-check", "audit"):
        s = sub.add_parser(name)
        s.add_argument("--case", required=True, choices=sorted(CASES))
        if name != "plan-check":
            s.add_argument("--draw", type=int, required=True, choices=DRAWS)
        if name in ("preflight", "learn", "m2c", "reprove"):
            s.add_argument("--host", required=True)
        if name == "audit":
            s.add_argument("--host", default="eda-2", help="any host (shared storage); zero Jasper")
        if name == "m2c":
            s.add_argument("--allow-same-host", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "stage":
        out = stage(a.host)
    elif a.cmd == "plan-check":
        out = rp_con.plan_check(a.case)
    elif a.cmd == "preflight":
        out = rp_con.preflight(a.case, a.host, a.draw)
    elif a.cmd == "learn":
        out = rp_con.learn(a.case, a.host, a.draw)
    elif a.cmd == "m2c":
        out = m2c(a.case, a.draw, a.host, a.allow_same_host)
    elif a.cmd == "reprove":
        rp_con.rebind()
        out = reprove(a.case, a.draw, a.host)
    elif a.cmd == "final-check":
        out = rp_con.final_check(a.case, a.draw)
    else:
        out = rp_con.audit(a.case, a.draw, a.host)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    if a.cmd in ("learn", "m2c"):
        return 3 if out.get("refused") else 0
    if a.cmd == "reprove":
        return 0 if out.get("valid") else 2
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
