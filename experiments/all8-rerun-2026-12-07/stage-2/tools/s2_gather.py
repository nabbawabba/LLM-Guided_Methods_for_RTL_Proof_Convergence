#!/usr/bin/env python3
"""All-8 rerun stage 2: gather the pools and phase-2 lists of a stage-1 draw (client side; read only on the server and on
the stage-1 records; zero Jasper, zero model). Nothing happens at import.

A copy of Stage AU's au_gather.py (sha256 in pins.json; never imported or edited) plus Stage AW's T = 450 step
(aw_gather.t450). The rules are unchanged. Changes, of location only:
  * draws 22-27 map to the stage-1 BH global cells (INTERFACE.md; draw 21 is void and refused): local record
    all8-rerun-2026-12-07/stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/ (cell.json,
    telemetry.jsonl, h-response.json, h2-response.json, acceptance.json); the server cell and its stamps are read
    from cell.json's server_cell (stamps at <server parent>/stamps/<cell>-final-<branch>.jsonl);
  * output to all8-rerun-2026-12-07/stage-2/pools/d<d>-{helpers,pools,p2list,pools-T450,p2list-T450}.json, written once
    (exclusive create);
  * `--replay-aw D --out-dir DIR` (test only): the stored Stage AW draw D (16 or 17) through the same code, written to
    DIR (never stage-2/pools), to compare with stage-aw/pools/d<D>-*.json;
  * a stage-1 record without `b2` or without `pair` is refused loudly (the layout must be Stage AE's), except a cell
    that ended at P0 with both properties proved (a8_gd.py natural_completion_p0): no helper, BH alone = P0 end;
  * gather refuses unless every cell's acceptance.json `technically_valid` is true (stage-1 validity, which reads
    audit-all8.json); the `width` block of acceptance.json is never read;
  * `bh-alone --cell-dir D [--ssh-host H]` (read only): one cell's BH-alone seconds beside cell.json's raw t.
The Stage AU docstring follows.

  python3 -B s2_gather.py gather --draw 22 [--ssh-host eda-3]
  python3 -B s2_gather.py check --draw 22          # dry: which records exist / are finished; writes nothing; no ssh
  python3 -B s2_gather.py gather --draw 22 --compare [--ssh-host eda-3]   # read only: re-derive, compare with stored
  Draw 25's SLT is the registered repeat slt-28 (s2_paths.SUBSTITUTES; registration-slt-28.json and its sha256 are
  recorded under "substitutions"; refused if the registration is missing or slt-28 is not technically valid).
  python3 -B s2_gather.py gather --replay-aw 16 --out-dir DIR [--ssh-host eda-3]

Stage AU: after phase 1 of a draw, gather the pool P(d, 600) with Stage AR's rule and checks, the BH-alone credits,
and the phase-2 cell list (client side; read only on the server; zero Jasper, zero model). Nothing happens at import.

  python3 -B stage-au/tools/au_gather.py gather --draw 14 [--ssh-host eda-3]
      -> stage-au/pools/d14-helpers.json   Stage AR helpers.json format (one certification record per helper)
         stage-au/pools/d14-pools.json     {"d14-T600": {"pool": ["case/cid@t", ...], "dropped": [...]}} (AR format)
         stage-au/pools/d14-p2list.json    BH-alone credits per instruction x property and the phase-2 cell list
  python3 -B stage-au/tools/au_gather.py gather --draw 5 --out-dir DIR   # a stored draw (1, 2, 5): reproduction check

Rule (Stage AR, stage-ar/tools/ar_gather.py + ar_server.py pool()):
  certified helpers  the cell's direct_global helpers: b2.batch1.certified then b2.child.certified (stored order),
                     expression from h-response.json / h2-response.json; n = 1-based position in that order. When the
                     server cell has final-shared/request.json (every unforked cell with a final), its certificates must
                     equal that list (candidate id, batch, expression, order), all of kind direct_global, and every
                     assume line of final-shared/solve/script.tcl must equal "{<expression>}" byte for byte; a forked
                     cell (no final-shared) uses the local record only and says so. Stage AR's 27 cells give the same
                     list from the local route (test_au.py).
  certification time t_cert = t_rel of the single telemetry record (kind ssh, rc 0) labelled h-proof-<cid> (root) or
                     child-h-proof-<cid> (child): case-clock seconds, the BH credit convention.
  pool               t_cert <= 600, sorted by (case order add xori srai jalr sw bge andi sb slt, n), exact duplicate
                     expressions dropped (first kept), "case/cid@t" with t to one decimal.
BH alone (Stage P collect.py bh_times, re-implemented, not imported): pair.arms.bh.credited; a credit whose stage starts
  with "final" takes the determination stamp F + (verdict line t - wrapper_start t) from
  <server parent>/stamps/<cell>-final-<branch>.jsonl (F = that branch's final dispatch_t; branch = first of shared / bh /
  m2 whose final launched); cfinal and earlier stages keep their call-end time; credited only if <= 1800.
Phase-2 list: every instruction with RD or PC not determined at case clock <= 600 in its own phase-1 cell.
"""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent                              # all8-rerun-2026-12-07/stage-2/tools
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import s2_paths as SP                                                # noqa: E402
STAGE = SP.STAGE
L = SP.OLD                                                           # read only
CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
T_POOL = 600.0
LIMIT = 1800.0
NEW_DRAWS = SP.DRAWS
REPLAY = {"draw": None}                                              # --replay-aw: Stage AW cells (test only)
sys.dont_write_bytecode = True
TARGET_OF = {"testbench.checker_inst.o_rd_wdata_match": "rd", "testbench.checker_inst.o_pc_wdata_match": "pc"}
VERDICT = re.compile(r'(\d+)\.(\d+)\.(\S+): The property "([^"]+)" was (\w+) in ([0-9.]+) s')
ENV = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))


def cell_of(d, c):
    """(stage folder, cell id) of the BH global cell of draw d, case c."""
    if REPLAY["draw"] is not None and d == REPLAY["draw"]:
        return "stage-aw", "aw-g-%s-%d" % (c, d)
    if d in NEW_DRAWS:
        return "stage-1", SP.stage1_cell_dir(d, c).name
    raise SystemExit("draw %s: not a stage-1 draw %s" % (d, NEW_DRAWS))


def cell_dir(d, c):
    stage, cid = cell_of(d, c)
    if stage == "stage-1":
        return SP.stage1_cell_dir(d, c)
    return L / stage / "tools-global" / "roots" / ("%s-%d" % (c, d)) / "client" / "cells" / cid


def ssh(host, cmd, timeout=300, stdin=None):
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, cmd], input=stdin,
                       capture_output=True, text=True, timeout=timeout, env=ENV)
    return p.returncode, p.stdout, p.stderr


# ---------------------------------------------------------------- certified helpers (local route) ----------------
def local_helpers(d, c, D=None):
    D = Path(D) if D else cell_dir(d, c)
    rec = json.loads((D / "cell.json").read_text())
    if p0_complete(rec):                     # a8_gd: both properties proved in P0, the cell ended there: no helper
        return rec, []
    if "b2" not in rec or "pair" not in rec:
        raise SystemExit("%s: cell.json has no %s: not the Stage AE layout this gather reads"
                         % (D.name, [k for k in ("b2", "pair") if k not in rec]))
    b2 = rec.get("b2") or {}
    rows = [json.loads(x) for x in (D / "telemetry.jsonl").read_text().splitlines() if x.strip()]
    sshrows = [r for r in rows if r.get("kind") == "ssh"]
    out = []
    for batch, key, resp, prefix in (("root", "batch1", "h-response.json", "h-proof-"),
                                     ("child", "child", "h2-response.json", "child-h-proof-")):
        cert = list((b2.get(key) or {}).get("certified") or [])
        if not cert:
            continue
        cands = {x["id"]: x["expression"] for x in json.loads((D / resp).read_text()).get("candidates") or []}
        direct = (b2.get(key) or {}).get("direct") or {}
        for cid in cert:
            if direct.get(cid) not in (None, "proved_global"):
                raise SystemExit("%s: %s certified but direct %s" % (D.name, cid, direct.get(cid)))
            if cid not in cands:
                raise SystemExit("%s: certified %s has no expression in %s" % (D.name, cid, resp))
            lab = prefix + cid
            hit = [r for r in sshrows if r.get("label") == lab and r.get("rc") == 0]
            if len(hit) != 1:
                raise SystemExit("%s: %d telemetry records for %s" % (D.name, len(hit), lab))
            n = len(out) + 1
            out.append({"draw": d, "case": c, "cell": D.name, "assume": "civ_gh_cert_%d" % n, "n": n,
                        "candidate_id": cid, "batch": batch, "t_cert": round(hit[0]["t_rel"], 2),
                        "stamp": "telemetry ssh %s t_rel" % lab, "expression": cands[cid],
                        "line": "assume -name civ_gh_cert_%d {%s}\n" % (n, cands[cid])})
    return rec, out


def p0_complete(rec):
    """A cell that ended at P0 with both properties proved (natural_completion_p0; a8_gd.py can end a cell there)."""
    return "pair" not in rec and "natural_completion_p0" in json.dumps({k: rec.get(k) for k in ("outcome", "stop",
                                                                                                "end", "reason")})


def substitution(d, c):
    """The registered repeat standing in for (d, c), checked; None if there is none. Raises SystemExit (refusal)
    when the registration file is missing or wrong, the repeat's record is missing, or its report is not
    technically valid. The replaced cell is never read."""
    s = SP.SUBSTITUTES.get((d, c))
    if s is None:
        return None
    reg = Path(s["registration"])
    if not reg.is_file():
        raise SystemExit("substitution %s -> %s for draw %d refused: registration file missing: %s"
                         % (s["replaces"], s["root"], d, reg))
    raw = reg.read_bytes()
    try:
        doc = json.loads(raw)
    except ValueError:
        raise SystemExit("substitution refused: registration %s is not JSON" % reg)
    if doc.get("root") != s["root"] or doc.get("repeats") != s["replaces"]:
        raise SystemExit("substitution refused: registration %s names root %r repeats %r (want %r, %r)"
                         % (reg, doc.get("root"), doc.get("repeats"), s["root"], s["replaces"]))
    D = SP.stage1_cell_dir(d, c)
    if not (D / "cell.json").is_file():
        raise SystemExit("substitution %s -> %s for draw %d refused: no cell.json at %s (%s has not run or not "
                         "finished writing)" % (s["replaces"], s["root"], d, D, s["root"]))
    ok, why = stage1_valid(D)
    if ok is not True:
        raise SystemExit("substitution %s -> %s for draw %d refused: %s report not technically valid (%s)"
                         % (s["replaces"], s["root"], d, s["root"], why))
    import hashlib
    return {"draw": d, "case": c, "replaces": s["replaces"], "used_root": s["root"], "cell": D.name,
            "cell_dir": str(D), "registration": str(reg), "registration_sha256": hashlib.sha256(raw).hexdigest(),
            "technically_valid": True, "rule": "registered technical repeat (stage-1 a8_gs.py); the replaced cell's "
                                               "record is never read"}


def cell_commit(rec):
    return {k: v for k, v in (("expected_commit", rec.get("expected_commit")),
                              ("all8.commit", (rec.get("all8") or {}).get("commit")),
                              ("server_head", rec.get("server_head"))) if v is not None}


def stage1_valid(D):
    """Stage-1 validity: acceptance.json `technically_valid` only (it reads audit-all8.json). The `width` block of
    acceptance.json is a leftover that says "not valid" and is never read here."""
    acc = Path(D) / "acceptance.json"
    if not acc.is_file():
        return None, "no acceptance.json"
    v = json.loads(acc.read_text()).get("technically_valid")
    return v, ("acceptance.json technically_valid %r" % v) + ("" if (Path(D) / "audit-all8.json").is_file()
                                                             else "; audit-all8.json missing")


REMOTE = r'''
import json, os, sys
dirs = json.loads(sys.argv[1]); out = {}
for k, p in dirs.items():
    q = p + "/final-shared/request.json"
    if not os.path.isfile(q):
        out[k] = None
        continue
    r = json.load(open(q))
    lines = [l for l in open(p + "/final-shared/solve/script.tcl").read().splitlines(True)
             if l.startswith("assume -name civ_gh_cert_")]
    out[k] = {"certificates": r["certificates"], "lines": lines}
print(json.dumps(out))
'''


def server_check(d, recs, local, host):
    """Stage AR's server check, cell by cell; returns {case: 'final-shared: N certificates equal' | 'no final-shared'}."""
    dirs = {c: recs[c]["server_cell"] for c in CASES9}
    rc, so, se = ssh(host, "python3 -I - %s" % shlex.quote(json.dumps(dirs)), stdin=REMOTE)
    if rc != 0:
        raise SystemExit("server read failed rc=%s: %s" % (rc, se[-800:]))
    srv = json.loads(so)
    out = {}
    for c in CASES9:
        s = srv.get(c)
        if s is None:
            out[c] = "no final-shared (forked cell or no final): local record only"
            continue
        byname = {l.split()[2]: l for l in s["lines"]}
        certs = s["certificates"]
        mine = local[c]
        if len(certs) != len(mine):
            raise SystemExit("%s: server %d certificates, local %d" % (recs[c]["cell"], len(certs), len(mine)))
        for cert, h in zip(certs, mine):
            if cert.get("kind") != "direct_global":
                raise SystemExit("%s: certificate kind %s" % (recs[c]["cell"], cert.get("kind")))
            if (cert["candidate_id"], cert.get("batch", "root"), cert["expression"], cert["assume"]) != \
                    (h["candidate_id"], h["batch"], h["expression"], h["assume"]):
                raise SystemExit("%s: certificate %s differs from the local record" % (recs[c]["cell"], cert["assume"]))
            if byname.get(cert["assume"]) != h["line"]:
                raise SystemExit("%s %s: script line differs from certificate" % (recs[c]["cell"], cert["assume"]))
        out[c] = "final-shared: %d certificates equal to the local record, script lines byte for byte" % len(certs)
    return out


def pool(helpers, d, T=T_POOL):
    hs = [h for h in helpers if h["draw"] == d and h["t_cert"] <= T]
    hs.sort(key=lambda h: (CASES9.index(h["case"]), h["n"]))
    seen, out, dup = {}, [], []
    for h in hs:
        if h["expression"] in seen:
            dup.append({"helper": "%s/%s" % (h["case"], h["candidate_id"]), "same_as": seen[h["expression"]]})
            continue
        seen[h["expression"]] = "%s/%s" % (h["case"], h["candidate_id"])
        out.append(h)
    return out, dup


def pools_doc(helpers, d, T=600):
    p, dup = pool(helpers, d, T)
    return {"d%d-T%d" % (d, T): {"pool": ["%s/%s@%.1f" % (h["case"], h["candidate_id"], h["t_cert"]) for h in p],
                                 "dropped": dup}}


# ---------------------------------------------------------------- BH alone (Stage P bh_times) ----------------------
def final_branch(rec):
    for name in ("shared", "bh", "m2"):
        fin = ((rec.get("branches") or {}).get(name) or {}).get("final") or {}
        if fin.get("launched"):
            return name, fin
    return None, {}


def stamps_rows(host, server_cell, final_dir):
    path = "%s/stamps/%s-%s.jsonl" % (os.path.dirname(server_cell), os.path.basename(server_cell), final_dir)
    rc, so, _ = ssh(host, "cat %s 2>/dev/null" % shlex.quote(path), timeout=120)
    rows = [json.loads(x) for x in so.splitlines() if x.strip()]
    return path, rows or None


def determination(rows, F):
    start = next((r["t"] for r in rows if r.get("event") == "wrapper_start"), None)
    out = {}
    for r in rows:
        m = VERDICT.search(r.get("line", ""))
        if m and start is not None:
            t = TARGET_OF.get(m.group(4), m.group(4))
            out[t] = {"verdict": m.group(5), "case_clock_determined": F + (r["t"] - start)}
    return out


def bh_times(rec, host):
    """{target: t or None} and {target: how}: the BH-alone credit inside 1,800 s.
    Source: cell.json pair.arms.bh.credited.<target> {stage, t}. For a stage starting with "final", t there is the
    final's call-end time and is replaced by the determination stamp F + (verdict line t - wrapper_start t) from the
    server file <server parent>/stamps/<cell>-final-<branch>.jsonl, F = cell.json branches.<branch>.final.dispatch_t.
    P0 and retry credits keep cell.json's t (the call-end time of that 60 s step, as in Stage P / AW)."""
    if p0_complete(rec):
        t = ((rec.get("stages") or {}).get("p0") or {}).get("end_t")
        return ({x: (round(t, 3) if t is not None and t <= LIMIT else None) for x in ("rd", "pc")},
                {x: "p0 (natural completion; P0 call-end time)" for x in ("rd", "pc")})
    arms = ((rec.get("pair") or {}).get("arms") or {}).get("bh") or {}
    cred = {t: dict(v) for t, v in (arms.get("credited") or {}).items()}
    how = {t: str(v.get("stage")) for t, v in cred.items()}
    branch, fin = final_branch(rec)
    if host and branch and fin.get("dispatch_t") is not None and \
            any(str(v.get("stage", "")).startswith("final") for v in cred.values()):
        path, rows = stamps_rows(host, rec["server_cell"], "final-%s" % branch)
        if rows:
            det = determination(rows, fin["dispatch_t"])
            for t, v in cred.items():
                if str(v.get("stage", "")).startswith("final") and (det.get(t) or {}).get("verdict") == "proven":
                    v["t"] = det[t]["case_clock_determined"]
                    how[t] += " (determination stamp)"
        else:
            for t, v in cred.items():
                if str(v.get("stage", "")).startswith("final"):
                    how[t] += " (NO stamps file: call-end time)"
    times = {t: None for t in ("rd", "pc")}
    for t, v in cred.items():
        if v.get("t") is not None and v["t"] <= LIMIT:
            times[t] = round(v["t"], 3)
    return times, how


def finished(rec):
    return rec.get("outcome") is not None and rec.get("wall") is not None


# ---------------------------------------------------------------- gather ------------------------------------------
def gather(d, host, out_dir):
    recs, local, problems = {}, {}, []
    subs = [x for x in (substitution(d, c) for c in CASES9) if x]          # refuses loudly before anything is read
    for c in CASES9:
        D = cell_dir(d, c)
        if not (D / "cell.json").is_file():
            problems.append("%s: no cell.json" % D.name)
            continue
        ok, why = stage1_valid(D)
        if ok is not True:
            problems.append("%s: not valid by stage-1 (%s)" % (D.name, why))
        rec, hs = local_helpers(d, c, D)
        if not finished(rec):
            problems.append("%s: not finished (outcome %s)" % (D.name, rec.get("outcome")))
        recs[c], local[c] = rec, hs
    if problems:
        raise SystemExit("gather refused: %s" % problems)
    checks = server_check(d, recs, local, host)
    helpers = [h for c in CASES9 for h in local[c]]
    cells = {"%d/%s" % (d, c): {"cell": recs[c]["cell"], "server": recs[c]["server_cell"],
                                "telemetry": str(cell_dir(d, c) / "telemetry.jsonl"), "certificates": len(local[c]),
                                "server_check": checks[c],
                                "classification": (recs[c].get("pair") or {}).get("classification"),
                                "outcome": recs[c].get("outcome")} for c in CASES9}
    bh, listed, reasons = {}, [], {}
    for c in CASES9:
        times, how = bh_times(recs[c], host)
        valid = stage1_valid(cell_dir(d, c))[0]
        bh[c] = {"rd": times["rd"], "pc": times["pc"], "how": how, "technically_valid": valid}
        late = [t for t in ("rd", "pc") if times[t] is None or times[t] > T_POOL]
        if late:
            listed.append(c)
            reasons[c] = {t: ("not proved in 1,800 s" if times[t] is None else "%.1f s > 600" % times[t]) for t in late}
    hdoc = {"cells": cells, "helpers": helpers}
    extra = {}
    if d not in SP.LEGACY_GATHER_DRAWS:            # new fields only for draws gathered after December 8
        commits = {c: cell_commit(recs[c]) for c in CASES9}
        extra = {"substitutions": subs, "stage1_commits": commits,
                 "stage1_commit_ids": sorted({v for x in commits.values() for v in x.values()})}
        hdoc.update(extra)
    pdoc = pools_doc(helpers, d)
    ldoc = {"draw": d, "rule": "listed = RD or PC of the instruction not determined at case clock <= 600 in its own "
                               "phase-1 cell (BH alone, Stage P bh_times with determination stamps)",
            "bh_alone": bh, "list": listed, "reasons": reasons, "pool_key": "d%d-T600" % d,
            "pool_size": len(pdoc["d%d-T600" % d]["pool"]), "dropped": pdoc["d%d-T600" % d]["dropped"]}
    if extra:
        ldoc["substitutions"] = subs
    if out_dir is None:
        return hdoc, pdoc, ldoc
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, doc in (("helpers", hdoc), ("pools", pdoc), ("p2list", ldoc)):
        with open(out_dir / ("d%d-%s.json" % (d, name)), "x") as f:
            f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return hdoc, pdoc, ldoc


def t450(d, out_dir, T=450):
    """Stage AW's aw_gather.t450, copied: the T = 450 pool and list from the stored gather output of draw d (no ssh).
    Writes new files only."""
    out_dir = Path(out_dir)
    hdoc = json.loads((out_dir / ("d%d-helpers.json" % d)).read_text())
    ldoc6 = json.loads((out_dir / ("d%d-p2list.json" % d)).read_text())
    pdoc, ldoc = t450_docs(d, hdoc, ldoc6, T)
    for name, doc in (("pools-T%d" % T, pdoc), ("p2list-T%d" % T, ldoc)):
        with open(out_dir / ("d%d-%s.json" % (d, name)), "x") as f:
            f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return pdoc, ldoc


def t450_docs(d, hdoc, ldoc6, T=450):
    pdoc = pools_doc(hdoc["helpers"], d, T)
    key = "d%d-T%d" % (d, T)
    bh = ldoc6["bh_alone"]
    listed = [c for c in CASES9 if any(bh[c][t] is None or bh[c][t] > T for t in ("rd", "pc"))]
    reasons = {c: {t: ("not proved in 1,800 s" if bh[c][t] is None else "%.1f s > %d" % (bh[c][t], T))
                   for t in ("rd", "pc") if bh[c][t] is None or bh[c][t] > T} for c in listed}
    ldoc = {"draw": d, "rule": "listed = RD or PC of the instruction not determined at case clock <= %d in its own "
                               "phase-1 cell (the bh_alone times of d%d-p2list.json)" % (T, d),
            "bh_alone": bh, "list": listed, "reasons": reasons, "pool_key": key, "pool_size": len(pdoc[key]["pool"]),
            "dropped": pdoc[key]["dropped"], "source": "d%d-helpers.json, d%d-p2list.json" % (d, d)}
    if "substitutions" in ldoc6:
        ldoc["substitutions"] = ldoc6["substitutions"]
    return pdoc, ldoc


def compare(d, host):
    """Read only: re-derive draw d's gather in memory and compare it with the stored stage-2/pools files byte for
    byte (same serialisation). Writes nothing."""
    hdoc, pdoc, ldoc = gather(d, host, None)
    p450, l450 = t450_docs(d, hdoc, ldoc)
    out = {}
    for name, doc in (("helpers", hdoc), ("pools", pdoc), ("p2list", ldoc), ("pools-T450", p450),
                      ("p2list-T450", l450)):
        f = STAGE / "pools" / ("d%d-%s.json" % (d, name))
        new = json.dumps(doc, indent=1, sort_keys=True) + "\n"
        out[name] = "absent" if not f.is_file() else ("equal" if f.read_text() == new else "DIFFERENT")
    return out


def n_certified(d, c, D):
    try:
        return len(local_helpers(d, c, D)[1])
    except (SystemExit, OSError, ValueError, KeyError) as e:     # a running cell: record not complete yet
        return "not readable yet: %s" % str(e)[:120]


def check(d):
    """Dry: per instruction, whether the stage-1 record exists, has the Stage AE layout and has finished."""
    rows, ready = {}, True
    for c in CASES9:
        if (d, c) in SP.SUBSTITUTES:
            try:
                substitution(d, c)
            except SystemExit as e:
                rows[c], ready = "REFUSED: %s" % e, False
                continue
        D = cell_dir(d, c)
        if not (D / "cell.json").is_file():
            rows[c], ready = "no cell.json at %s" % D, False
            continue
        rec = json.loads((D / "cell.json").read_text())
        miss = [k for k in (("server_cell",) if p0_complete(rec) else ("b2", "pair", "server_cell")) if k not in rec]
        fin = finished(rec)
        ok, why = stage1_valid(D)
        rows[c] = {"cell": D.name, "finished": fin, "missing_keys": miss, "outcome": rec.get("outcome"),
                   "telemetry": (D / "telemetry.jsonl").is_file(), "stage1_valid": why,
                   "certified": (None if miss else n_certified(d, c, D))}
        ready = ready and fin and not miss and rows[c]["telemetry"] and ok is True
    out = {f: (STAGE / "pools" / ("d%d-%s.json" % (d, f))).is_file() for f in
           ("helpers", "pools", "p2list", "pools-T450", "p2list-T450")}
    return {"draw": d, "ready_to_gather": ready and not any(out.values()), "cells": rows, "outputs_exist": out}


def bh_alone_one(D, host):
    """Read only: one stage-1 cell's BH-alone seconds (as the table takes them) beside cell.json's raw t."""
    D = Path(D)
    rec, hs = local_helpers(None, None, D)
    times, how = bh_times(rec, host)
    raw = {t: v.get("t") for t, v in (((rec.get("pair") or {}).get("arms") or {}).get("bh") or {}).get(
        "credited", {}).items()}
    return {"cell": D.name, "stage1_valid": stage1_valid(D)[1], "outcome": rec.get("outcome"),
            "reason": (rec.get("pair") or {}).get("reason"), "bh_alone_s": times, "how": how,
            "cell_json_pair_bh_credited_t (raw)": raw,
            "certified": [(h["batch"], h["candidate_id"], h["t_cert"]) for h in hs],
            "pool_T450": len([h for h in hs if h["t_cert"] <= 450]),
            "pool_T600": len([h for h in hs if h["t_cert"] <= 600])}


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if a and a[0] == "bh-alone" and "--cell-dir" in a[:-1]:
        host = a[a.index("--ssh-host") + 1] if "--ssh-host" in a[:-1] else None
        print(json.dumps(bh_alone_one(a[a.index("--cell-dir") + 1], host), indent=1))
        return 0
    if a and a[0] == "check" and "--draw" in a[:-1]:
        v = check(int(a[a.index("--draw") + 1]))
        print(json.dumps(v, indent=1))
        return 0 if v["ready_to_gather"] else 1
    if not a or a[0] != "gather" or not ("--draw" in a[:-1] or "--replay-aw" in a[:-1]):
        print(__doc__)
        return 2
    host = a[a.index("--ssh-host") + 1] if "--ssh-host" in a[:-1] else "eda-3"
    if "--compare" in a and "--draw" in a[:-1]:
        d = int(a[a.index("--draw") + 1])
        if d not in NEW_DRAWS:
            raise SystemExit("draw %d is not a stage-1 draw %s" % (d, NEW_DRAWS))
        v = compare(d, host)
        print(json.dumps({"draw": d, "compare_with_stored": v}, indent=1))
        return 0 if all(x == "equal" for x in v.values()) else 1
    if "--replay-aw" in a[:-1]:
        d = int(a[a.index("--replay-aw") + 1])
        if d not in (16, 17) or "--out-dir" not in a[:-1]:
            raise SystemExit("--replay-aw takes 16 or 17 and needs --out-dir")
        out_dir = Path(a[a.index("--out-dir") + 1]).resolve()
        if out_dir == (STAGE / "pools").resolve() or str(out_dir).startswith(str(L.resolve())):
            raise SystemExit("a replay writes neither to stage-2/pools nor under the stored stages")
        REPLAY["draw"] = d
    else:
        d = int(a[a.index("--draw") + 1])
        if d not in NEW_DRAWS:
            raise SystemExit("draw %d is not a stage-1 draw %s" % (d, NEW_DRAWS))
        if "--out-dir" in a[:-1]:
            raise SystemExit("a stage-1 draw is written to stage-2/pools only")
        out_dir = STAGE / "pools"
    hdoc, pdoc, ldoc = gather(d, host, out_dir)
    _, l450 = t450(d, out_dir)
    print(json.dumps({"draw": d, "helpers": len(hdoc["helpers"]), "pool_size": ldoc["pool_size"],
                      "dropped": len(ldoc["dropped"]), "phase2_list": ldoc["list"], "reasons": ldoc["reasons"],
                      "server_checks": {k: v["server_check"] for k, v in hdoc["cells"].items()},
                      "t450": {"pool_size": l450["pool_size"], "list": l450["list"]},
                      "out_dir": str(out_dir)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
