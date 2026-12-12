#!/usr/bin/env python3
"""Stage 4 per-cell validity check (zero model, zero Jasper; ssh read-only). Fails LOUDLY when any Jasper call of a cell
is recorded at a width other than 8, or when a setting differs from the old cell of the same method.

  python3 -B tools/s4_check.py a8-m1r-add-41 [a8-b0-sb-42 ...] [--ssh-host eda-2]

Writes stage-4/checks/<cell>.json; prints one VALID / INVALID line per cell (INVALID lines list every reason); exit 0
only when every named cell is valid.

BC / M1 cell a8-<bc|m1r>-<case>-<d>. Reference: the Stage AI cell rai-<bc|m1r>-<case>-3 (the third draw of Table 1,
itself checked render-identical to Stage U / Z / O), read from boundary-rfram-2026-12-01/stage-ai (read only).
  width  W1 every learning native call in the launcher result (result.json native_calls) at 8, at least one;
         W2 the cut final (if dispatched): final_engine_jobs 8, final tool --jobs 8, its cut call at 8;
         W3 lfi_attrib (Stage I attribution, --jobs 8) attributed, or the Stage U / Z / AI "no final needed" reading;
         W4 s4_width.py on the server over the server cell and its final directory: every native run whose script lies
            there at 8 in manifest, launch.tcl, readback (when declared) and jg.log; count >= W1 + final.
  settings (new == reference): SETTINGS_FRESH, SETTINGS_LAUNCHER and the normalised launcher commands below, the
         claude CLI version, the local peer's per-file sha256, the pinned server source (HEAD 3bccd14, clean, before
         and after), and the final's limit rule L = min(1800, floor(1800 - elapsed_before_final - 25)).
  cell   ro_show technically_valid (completed, lane released, learning at 8, final completed at 8, attributed), or
         the "valid (no final needed)" reading.
B0 a8-b0-<case>-<d>. Reference: Stage AI's call.json of the same case (server, read only).
  width  call.json engine_jobs 8; b0.json classification.engine_jobs 8 and fairness.width_readback_matches; s4_width
         over the --out directory, which must contain b0.json's run.
  settings kind, nominal_seconds, engine_jobs, worktree, worktree_head 55e06332, worktree_clean, and the command equal
         to the reference except --out; draw == d.
  cell   rc 0, audit_rc 0, audit admissible with classification_matches (as ai_show.py / zb0_show.py).
"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
STAGE = TOOLS.parent
L = STAGE.parent.parent / "boundary-rfram-2026-12-01"
REF_STAGE = L / "stage-ai"
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = f"{FP}/artifacts/all8-rerun-20261207/stage-4"
REF_AREA = f"{FP}/artifacts/boundary-rfram-20261201/stage-ai"
PIN = "3bccd143a0154657d0510c9b77162667749428d4"
PIN_B0 = "55e063328659f0febdbf3eacd6c760fe1282d6b5"
CELL = re.compile(r"a8-(bc|m1r|b0)-([a-z]+)-(\d+)")
DRAWS = (41, 42, 43, 51, 52, 53)
SETTINGS_FRESH = [
    ("arm",), ("case",), ("kind",),
    ("policy", "total_seconds"), ("policy", "learning_seconds"), ("policy", "final_max_seconds"),
    ("policy", "final_min_seconds"), ("policy", "reserve_seconds"), ("policy", "engine_jobs_per_call"),
    ("policy", "clock"),
    ("stage_i", "boundary"), ("stage_i", "final"), ("stage_i", "cut_share"), ("stage_i", "clock"),
    ("stage_i", "tools"), ("stage_i", "pin", "commit"), ("stage_i", "pin", "worktree"), ("stage_i", "pin", "branch"),
    ("stage_i", "wrapper_sha256"), ("stage_i", "fwl_local_sha256"),
    ("fresh_width_local", "arm"), ("fresh_width_local", "case"), ("fresh_width_local", "driving_property"),
    ("fresh_width_local", "max_turns"), ("fresh_width_local", "residual_depth"),
    ("fresh_width_local", "consumer_limits"), ("fresh_width_local", "learning_engine_jobs"),
    ("fresh_width_local", "final_engine_jobs"), ("fresh_width_local", "final_tool_sha256"),
    ("fresh_width_local", "controller_sha256"), ("fresh_width_local", "learn_seconds"),
    ("source", "commit"), ("source", "repository"), ("source", "final_tool_sha256"), ("source", "driver_sha256"),
    ("stage_4", "ri_local_sha256", "<ref:stage_ai>"), ("stage_4", "case_table_added", "<ref:stage_ai>")]
SETTINGS_LAUNCHER = ["arm", "boundary", "budget_seconds", "case", "commit", "effort", "model", "engine_jobs_per_call",
                     "execution_class", "m1", "max_c_rounds", "max_candidates", "max_turns", "shapes",
                     "launcher_sources", "kind"]


def get(d, path):
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def ssh(host, cmd, timeout=600):
    r = subprocess.run(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, cmd],
                       capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def since_of(utc):
    """'2026-12-08T03:04:05...' -> '20261208T020405Z' (one hour earlier, run-id form) or None."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)", str(utc or ""))
    if not m:
        return None
    import datetime as dt
    t = dt.datetime(*map(int, m.groups())) - dt.timedelta(hours=1)
    return t.strftime("%Y%m%dT%H%M%SZ")


def norm_commands(commands, cell, server_cell, runs, host):
    out = {}
    for k in ("start", "init"):
        out[k] = (commands.get(k) or "").replace(server_cell, "<CELL>")
    argv = list(commands.get("unattended_argv") or [])
    if argv:
        argv[0] = "<python>"
    out["unattended_argv"] = [str(x).replace(server_cell, "<CELL>").replace(runs, "<RUNS>").replace(cell, "<ID>")
                              for x in argv]
    out["unattended_argv"] = ["<HOST>" if (i > 0 and out["unattended_argv"][i - 1] == "--host") else x
                              for i, x in enumerate(out["unattended_argv"])]
    out["unattended_env"] = {k: v for k, v in (commands.get("unattended_env") or {}).items()}
    return out


def compare_settings(new, ref, new_cell, ref_cell):
    """Returns (rows, differing). new / ref = {'fresh', 'launcher'} records."""
    rows, diff = {}, []
    for path in SETTINGS_FRESH:
        if path[-1] == "<ref:stage_ai>":
            a, b = get(new["fresh"], path[:-1]), get(ref["fresh"], ("stage_ai",) + path[1:-1])
        else:
            a, b = get(new["fresh"], path), get(ref["fresh"], path)
        key = ".".join(p for p in path if not p.startswith("<"))
        rows[key] = {"new": a, "ref": b, "same": a == b}
        if a != b:
            diff.append(key)
    for k in SETTINGS_LAUNCHER:
        a, b = get(new["launcher"], (k,)), get(ref["launcher"], (k,))
        rows[f"launcher.{k}"] = {"new": a, "ref": b, "same": a == b}
        if a != b:
            diff.append(f"launcher.{k}")
    nc, rc = get(new["launcher"], ("preflight", "commands")) or {}, get(ref["launcher"], ("preflight", "commands")) or {}
    a = norm_commands(nc, new_cell, nc.get("server_cell", "?"), new["runs"], new["fresh"].get("host"))
    b = norm_commands(rc, ref_cell, rc.get("server_cell", "?"), ref["runs"], ref["fresh"].get("host"))
    for k in a:
        if k == "unattended_env":
            continue                                   # the local peer path; its content is compared below
        rows[f"command.{k}"] = {"new": a[k], "ref": b[k], "same": a[k] == b[k]}
        if a[k] != b[k]:
            diff.append(f"command.{k}")
    for k, path in (("claude_version", ("preflight", "claude", "version")),
                    ("peer_sources_sha256", ("preflight", "peer_sources"))):
        x, y = get(new["launcher"], path), get(ref["launcher"], path)
        rows[k] = {"new": x if k == "claude_version" else len(x or {}), "ref": y if k == "claude_version" else
                   len(y or {}), "same": x == y}
        if x != y:
            diff.append(k)
    return rows, diff


def fixed_checks(fresh, launcher):
    """Values that must hold whatever the reference says."""
    p = []
    srv = get(launcher, ("preflight", "server")) or {}
    if srv.get("head") != PIN or srv.get("porcelain"):
        p.append(f"server source at launch {srv.get('head')} porcelain={srv.get('porcelain')!r}, not {PIN} clean")
    for k in ("source_start", "source_end"):
        s = get(fresh, ("fresh_width_local", k)) or {}
        if s.get("head") != PIN or s.get("porcelain_lines") != 0:
            p.append(f"{k}: {s.get('head')} porcelain_lines={s.get('porcelain_lines')}")
    pol = fresh.get("policy") or {}
    if (pol.get("total_seconds"), pol.get("learning_seconds"), pol.get("final_max_seconds"), pol.get("reserve_seconds"),
            pol.get("engine_jobs_per_call")) != (1800.0, 1300.0, 1800, 25.0, 8):
        p.append(f"policy {pol}")
    fin = fresh.get("final") or {}
    if fin.get("launched"):
        rep = fin.get("report") or {}
        want = min(1800, math.floor(1800.0 - fin.get("elapsed_before_final", 0) - 25.0))
        if fin.get("prove_limit_seconds") != want:
            p.append(f"final limit {fin.get('prove_limit_seconds')} != min(1800, floor(1800 - elapsed - 25)) = {want}")
        if fin.get("final") != "cut":
            p.append(f"final mode {fin.get('final')}")
        src = rep.get("source") or {}
        if src.get("head") != PIN or src.get("clean") is not True:
            p.append(f"final source {src}")
    return p


def width_local(cell, fresh, result, report):
    p, calls = [], (get(result, ("native_calls", "calls")) or [])
    jobs = [c.get("engine_jobs") for c in calls]
    if not calls:
        p.append("W1 no learning native call in the launcher result")
    if any(j != 8 for j in jobs):
        p.append(f"W1 learning native calls at widths {sorted(set(map(str, jobs)))} (need all 8)")
    fin = fresh.get("final") or {}
    if fin.get("launched"):
        rep = fin.get("report") or {}
        cut = get(rep, ("parts", "cut", "call")) or {}
        if fin.get("final_engine_jobs") != 8 or rep.get("jobs") != 8 or cut.get("engine_jobs") != 8:
            p.append(f"W2 final widths: record {fin.get('final_engine_jobs')}, tool --jobs {rep.get('jobs')}, cut call "
                     f"{cut.get('engine_jobs')} (need 8)")
    att = (report or {}).get("attribution") or {}
    return p, len(calls), att


def check_local(cell, host):
    m = CELL.fullmatch(cell)
    arm, case, draw = m.group(1), m.group(2), int(m.group(3))
    fresh = load(STAGE / "cells" / cell / "fresh.json")
    out = {"cell": cell, "kind": arm, "case": case, "draw": draw, "problems": []}
    if fresh is None:
        out["pending"] = "no finished fresh.json (cell absent or still running)"
        return out
    launcher, result = load(STAGE / "runs" / cell / "cell.json"), load(STAGE / "runs" / cell / "result.json")
    ref_cell = f"rai-{arm}-{case}-3"
    ref = {"fresh": load(REF_STAGE / "cells" / ref_cell / "fresh.json"),
           "launcher": load(REF_STAGE / "runs" / ref_cell / "cell.json"), "runs": str(REF_STAGE / "runs")}
    new = {"fresh": fresh, "launcher": launcher or {}, "runs": str(STAGE / "runs")}
    if launcher is None or result is None:
        out["problems"].append("launcher cell.json or result.json missing")
    rows, diff = compare_settings(new, ref, cell, ref_cell)
    out["settings"] = {"reference": f"boundary-rfram-2026-12-01/stage-ai/cells/{ref_cell}", "compared": rows,
                       "differing": diff}
    out["problems"] += [f"setting differs from {ref_cell}: {k} (new {rows[k]['new']!r}, ref {rows[k]['ref']!r})"[:400]
                        for k in diff]
    out["problems"] += fixed_checks(fresh, launcher or {})
    if get(fresh, ("stage_4", "draw")) != draw:
        out["problems"].append(f"record draw {get(fresh, ('stage_4', 'draw'))} != {draw}")
    # reader / audit (writes stage-4/reports/<cell>.json once; zero model)
    sys.path.insert(0, str(TOOLS))
    import s4_show
    try:
        f = s4_show.facts(cell)
        reading = s4_show.valid_reading(cell, f)
        report = load(STAGE / "reports" / f"{cell}.json")
        out["credit_seconds"], out["valid_reading"] = f["credit_seconds"], reading
    except Exception as exc:
        out["problems"].append(f"report / audit not producible: {type(exc).__name__}: {exc}"[:400])
        reading, report = None, None
    if not reading:
        out["problems"].append("cell not technically valid by the Stage O / U / AI reading "
                               f"({(f['validity'] if reading is not None else {})})"[:600])
    wp, n_learning, att = width_local(cell, fresh, result or {}, report)
    out["problems"] += wp
    if report is not None and not att.get("attributed") and reading != "valid (no final needed)":
        out["problems"].append(f"W3 lfi_attrib not attributed: {att.get('problems')}"[:400])
    fin = fresh.get("final") or {}
    roots = [f"{A}/cells/{cell}"] + ([fin["out_dir"]] if fin.get("launched") and fin.get("out_dir") else [])
    bad_root = [r for r in roots if not r.startswith(A + "/")]
    if bad_root:
        out["problems"].append(f"server directories outside the stage-4 area: {bad_root}")
    need = n_learning + (1 if fin.get("launched") else 0)
    cmd = (f"python3 -B {A}/tools/s4_width.py --ws {FP} --jobs 8 --min-runs {max(1, need)} "
           + " ".join(f"--root {r}" for r in roots)
           + (f" --since {since_of(fresh.get('created_utc'))}" if since_of(fresh.get("created_utc")) else ""))
    rc, so, se = ssh(host, cmd)
    try:
        w = json.loads(so)
    except ValueError:
        w = {"ok": False, "problems": [f"s4_width unreadable (rc {rc}): {se[-300:]}"]}
    out["width_server"] = {k: w.get(k) for k in ("ok", "runs", "manifest_widths", "problems")}
    out["width_server"]["learning_calls_in_result"] = n_learning
    if not w.get("ok"):
        out["problems"] += [f"W4 {x}" for x in (w.get("problems") or ["s4_width failed"])]
    return out


def check_b0(cell, host, area=None, tag=None):
    """area / tag override the stage-4 location (used only to exercise this check on Stage AI's stored calls)."""
    m = CELL.fullmatch(cell)
    case, draw = m.group(2), int(m.group(3))
    out = {"cell": cell, "kind": "b0", "case": case, "draw": draw, "problems": []}
    area, tag = area or A, tag or f"b0-1800-d{draw}"
    outdir, calls = f"{area}/{tag}/serv_insn_{case}", f"{area}/{tag}-calls/{case}"
    ref_call = f"{REF_AREA}/b0-1800-r3-calls/{case}/call.json"
    parts = [f"echo; echo '@@{n}'; cat {p} 2>/dev/null; echo" for n, p in
             (("call", f"{calls}/call.json"), ("b0", f"{outdir}/b0.json"), ("audit", f"{calls}/audit.out"),
              ("ref", ref_call))]
    rc, so, se = ssh(host, "; ".join(parts), 120)
    blobs, key = {}, None
    for line in so.splitlines():
        if line.startswith("@@"):
            key = line[2:].strip()
            blobs[key] = []
        elif key:
            blobs[key].append(line)
    blobs = {k: "\n".join(v).strip() for k, v in blobs.items()}

    def js(s):
        try:
            return json.loads(s) if s else None
        except ValueError:
            return None
    call, b0, ref = js(blobs.get("call")), js(blobs.get("b0")), js(blobs.get("ref"))
    au = blobs.get("audit") or ""
    audit = js(au.splitlines()[-1]) if au else None
    if call is None:
        out["pending"] = "no call.json (not launched, still running, or lost)"
        return out
    if ref is None:
        out["problems"].append(f"reference {ref_call} unreadable")
        ref = {}
    rows, diff = {}, []
    for k in ("kind", "nominal_seconds", "engine_jobs", "worktree", "worktree_head", "worktree_clean"):
        rows[k] = {"new": call.get(k), "ref": ref.get(k), "same": call.get(k) == ref.get(k)}
        if call.get(k) != ref.get(k):
            diff.append(k)
    nrm = (lambda s: re.sub(r"--out \S+ ", "--out <OUT> ", s or ""))
    rows["command"] = {"new": nrm(call.get("command")), "ref": nrm(ref.get("command")),
                       "same": nrm(call.get("command")) == nrm(ref.get("command"))}
    if not rows["command"]["same"]:
        diff.append("command")
    if f"--out {outdir} " not in (call.get("command") or ""):
        out["problems"].append(f"command does not write to {outdir}")
    out["settings"] = {"reference": ref_call, "compared": rows, "differing": diff}
    out["problems"] += [f"setting differs from Stage AI {case}: {k}" for k in diff]
    if call.get("draw") != draw:
        out["problems"].append(f"call.json draw {call.get('draw')} != {draw}")
    if (call.get("worktree_head"), call.get("worktree_clean")) != (PIN_B0, "yes"):
        out["problems"].append(f"worktree {call.get('worktree_head')} clean={call.get('worktree_clean')}")
    if call.get("rc") != 0 or call.get("audit_rc") != 0:
        out["problems"].append(f"rc {call.get('rc')} audit_rc {call.get('audit_rc')}")
    if (audit or {}).get("status") != "admissible" or (audit or {}).get("classification_matches") is not True:
        out["problems"].append(f"audit {audit}"[:300])
    cl = (b0 or {}).get("classification") or {}
    if call.get("engine_jobs") != 8 or cl.get("engine_jobs") != 8 or \
            (cl.get("fairness") or {}).get("width_readback_matches") is not True:
        out["problems"].append(f"width: call.json {call.get('engine_jobs')}, b0.json {cl.get('engine_jobs')}, "
                               f"readback matches {(cl.get('fairness') or {}).get('width_readback_matches')} (need 8)")
    run_id = ((b0 or {}).get("run") or {}).get("run_id")
    cmd = (f"python3 -B {A}/tools/s4_width.py --ws {FP} --jobs 8 --root {outdir}"
           + (f" --expect-run {run_id}" if run_id else "")
           + (f" --since {since_of(call.get('start_utc'))}" if since_of(call.get("start_utc")) else ""))
    rc, so, se = ssh(host, cmd)
    try:
        w = json.loads(so)
    except ValueError:
        w = {"ok": False, "problems": [f"s4_width unreadable (rc {rc}): {se[-300:]}"]}
    out["width_server"] = {k: w.get(k) for k in ("ok", "runs", "manifest_widths", "problems")}
    if not w.get("ok"):
        out["problems"] += [f"W4 {x}" for x in (w.get("problems") or ["s4_width failed"])]
    targets = {}
    for full, t in (cl.get("targets") or {}).items():
        short = {"o_rd_wdata_match": "rd", "o_pc_wdata_match": "pc"}.get(full.split(".")[-1])
        if short:
            ok = t.get("label") in ("proven", "proved") and t.get("determined_seconds_from_anchor") is not None \
                and t["determined_seconds_from_anchor"] <= 1800
            targets[short] = round(t["determined_seconds_from_anchor"], 1) if ok else None
    out["credit_seconds"] = targets
    return out


def check(cell, host="eda-2"):
    m = CELL.fullmatch(cell or "")
    if not m or int(m.group(3)) not in DRAWS:
        raise SystemExit(f"not a stage-4 cell id: {cell!r} (a8-<bc|m1r|b0>-<case>-<41|42|43|51|52|53>)")
    out = check_b0(cell, host) if m.group(1) == "b0" else check_local(cell, host)
    if out.get("pending"):
        out["valid"] = None                            # nothing to judge yet; no check file is written
        return out
    out["valid"] = not out["problems"]
    folder = STAGE / "checks"
    folder.mkdir(exist_ok=True)
    (folder / f"{cell}.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("cells", nargs="+")
    p.add_argument("--ssh-host", default="eda-2")
    a = p.parse_args(argv)
    bad = 0
    for c in a.cells:
        r = check(c, a.ssh_host)
        if r["valid"] is None:
            print(f"PENDING {c}  ({r['pending']})")
        elif r["valid"]:
            print(f"VALID   {c}  credit {r.get('credit_seconds')}  width runs {(r.get('width_server') or {}).get('runs')}")
        else:
            bad += 1
            print(f"INVALID {c}  ({len(r['problems'])} problems)")
            for x in r["problems"]:
                print(f"   !! {x}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
