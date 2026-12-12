#!/usr/bin/env python3
"""Stage 5: BGE replay on the all-8 draws (stage-5/PROTOCOL.md). No model call anywhere in this tool.

One Jasper session per run, full design, 8 engine jobs, through the shared gate. In the session each helper of the
run's set is proved alone (assert, 60 s, in stored order, no helper assumed, as the stored BH direct helper proofs
do); the proved helpers are then assumed and BGE RD and PC are proved together (the stored BH final's form: header
of the stored bge-35 final script, `prove -property $original_targets`, here with determination stamps), limit 300 s.
Helper texts are the certificate expressions of the stored unit records, byte for byte.

Local verbs (client; ssh through the keep-alive shim):
  plan                         print the runs, their helpers, the source record and sha256 of every helper text
  preflight [--host H]         no Jasper: ssh, worktree b5c2476 clean, civ.tcl, gate reachable, prepared trees equal,
                               stored-script cross-check of every helper text; stages tool, call script and the run
                               scripts under artifacts/all8-rerun-20261207/stage-5/ (refuses to change a staged file)
  run [RUN ...] [--max N] [--hosts eda-1,eda-2,eda-3,eda-4] [--per-host 2] [--gate-limit 9] [--load-max 24]
                               launch loop; each session runs detached on the server in its own session (setsid);
                               the loop owns no cell and may be stopped at any time
  status                       state of every staged run (pid checked by its command line on its host)
  finish                       audit every ended run on the server; write checks/s5-results.json, checks/s5-table.md;
                               derive run C from B and print the commands to stage and launch it
  --rehearsal                  (preflight / run / status / finish) the rehearsal runs X-*; kept under
                               stage-5/rehearsal/ on the server and checks/rehearsal-* locally; never the 22 runs

Server verbs (called by the local verbs over ssh; Python 3.9, standard library only):
  _srv-stage, _srv-state, _srv-collect, _srv-events FILE
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AREA = FP + "/artifacts/all8-rerun-20261207"
SA = AREA + "/stage-5"
SA_REH = SA + "/rehearsal"
COMMIT = "b5c24768abec192d45da6302544593adfd7031ba"
WT = FP + "/worktrees/all8-rerun-20261207"
TEMPLATE_SRV = AREA + "/stage-3/global/bge-35/a8q-g-bge-35/final-shared/solve/script.tcl"
TEMPLATE_SHA = "320c1a11211dcd137e350e569aae3ac613e2a03e40663ead6fa3123a8b9417f0"
JOBS = 8
HELPER_LIMIT = 60
FINAL_LIMIT = 300
REH_FINAL_LIMIT = 60
ENV_ASSUMES = 5
QUEUE_TIMEOUT = 1800
ALIGN = ("bge-35", "h_pc_word_aligned")
# set E (PROTOCOL Addendum 2): the two helpers B found necessary, appended in this order to each failed unit's own
E_ADD = ("h_decode_and_pc_tracking", "h_pc_word_aligned")
E_UNITS = ["bge-31", "bge-32", "bge-33", "bge-34", "bge-22", "bge-23", "bge-24"]
SETS = ("A", "B", "C", "D", "E")
PROPS = {"o_rd_wdata_match": "RD", "o_pc_wdata_match": "PC"}

HERE = Path(__file__).resolve().parent
S5 = HERE.parent
W = S5.parent

# unit -> (local record dir relative to the all-8 root, server cell)
UNITS = {}
for _d in (31, 32, 33, 34, 35):
    UNITS["bge-%d" % _d] = ("stage-3/tools-global/q/roots/bge-%d/client/cells/a8q-g-bge-%d" % (_d, _d),
                            AREA + "/stage-3/global/bge-%d/a8q-g-bge-%d" % (_d, _d))
for _d in (22, 23, 24):
    UNITS["bge-%d" % _d] = ("stage-1/tools-global/roots/bge-%d/client/cells/a8-g-bge-%d" % (_d, _d),
                            AREA + "/stage-1/global/bge-%d/a8-g-bge-%d" % (_d, _d))
A_UNITS = ["bge-31", "bge-32", "bge-33", "bge-34"]
D_UNITS = ["bge-22", "bge-23", "bge-24"]
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30",
       "-o", "ServerAliveCountMax=10"]


# ----------------------------------------------------------------------------------------------------------- basics
def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def shs(s):
    return sha_bytes(s.encode())


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def now_utc():
    """Every timestamp from `date`."""
    return subprocess.check_output(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"], text=True).strip()


def jl(p):
    out = []
    try:
        with open(p, errors="replace") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def read_text(p):
    try:
        return Path(p).read_text(errors="replace")
    except OSError:
        return None


EXPR_OK = re.compile(r"^[A-Za-z0-9_ .()!&|=<>+\-*/%~^?:'\[\],]+$")


def check_expr(e, where):
    if "\n" in e or "\\" in e or "{" in e or "}" in e or ";" in e or "$" in e or not EXPR_OK.match(e):
        raise SystemExit("%s: helper text has a character this tool does not place in a Tcl brace word" % where)


# ------------------------------------------------------------------------------------------------- helper records
def unit_helpers(unit, root=None):
    """Own helpers (certified, kind direct_global, stored order), excluded certificates (not direct_global, e.g. a
    helper pending at a fork) and candidates the unit never certified. Read from the local unit records only."""
    root = Path(root) if root else W
    rel, server_cell = UNITS[unit]
    d = root / rel
    cell = json.loads((d / "cell.json").read_text())
    if cell.get("server_cell") != server_cell:
        raise SystemExit("%s: cell.json server_cell %s differs from %s" % (unit, cell.get("server_cell"), server_cell))
    fs = d / "final-shared.json"
    certs, src_file, ptr, stored = None, None, None, None
    if fs.exists():
        f = json.loads(fs.read_text())
        if f.get("launched") and ((f.get("original") or {}).get("certificates")):
            certs, src_file = f["original"]["certificates"], fs
            ptr, stored = "original.certificates[%d]", server_cell + "/final-shared/solve/script.tcl"
    if certs is None:
        roster = (((cell.get("branches") or {}).get("bh") or {}).get("cfinal") or {}).get("roster")
        if not roster:
            raise SystemExit("%s: no final-shared certificates and no BH cfinal roster" % unit)
        certs, src_file = roster, d / "cell.json"
        ptr, stored = "branches.bh.cfinal.roster[%d]", server_cell + "/cfinal-bh/solve/script.tcl"
    own, excluded = [], []
    for i, c in enumerate(certs):
        e = c["expression"]
        rec = {"unit": unit, "candidate_id": c["candidate_id"], "assume": c["assume"], "kind": c.get("kind"),
               "batch": c.get("batch") or "root", "expression": e, "sha256": shs(e),
               "source": "%s#%s" % (str(src_file.relative_to(root)), ptr % i), "stored_script": stored,
               "certificate_sha256": c.get("certificate_sha256")}
        if c.get("kind") == "direct_global":
            check_expr(e, "%s/%s" % (unit, c["candidate_id"]))
            own.append(rec)
        else:
            rec["why"] = "kind %s (not certified by the unit; pending at the fork)" % c.get("kind")
            excluded.append(rec)
    certified, candidates = [], []
    batches = (cell.get("ag") or {}).get("batches")
    if batches:
        for b in batches:
            certified += b.get("certified") or []
            candidates += [(x, b.get("run"), (b.get("direct") or {}).get(x), x in (b.get("pending") or []))
                           for x in b.get("candidates") or []]
    else:
        for k in ("batch1", "child"):
            b = (cell.get("b2") or {}).get(k) or {}
            certified += b.get("certified") or []
            candidates += [(x, k, (b.get("direct") or {}).get(x), x in (b.get("pending") or []))
                           for x in b.get("candidates") or []]
    if [h["candidate_id"] for h in own] != certified:
        raise SystemExit("%s: own certificates %s differ from the certified list %s"
                         % (unit, [h["candidate_id"] for h in own], certified))
    ex_ids = {h["candidate_id"] for h in excluded}
    not_cert = [{"candidate_id": x, "round": r, "direct": dv, "pending": p} for x, r, dv, p in candidates
                if x not in certified and x not in ex_ids]
    for h in excluded:
        if h["candidate_id"] not in [x for x, _, _, p in candidates if p]:
            raise SystemExit("%s: excluded %s is not a pending candidate" % (unit, h["candidate_id"]))
    return {"unit": unit, "own": own, "excluded": excluded, "not_certified": not_cert,
            "outcome": cell.get("outcome"), "server_cell": server_cell,
            "load_tcl": server_cell + "/job/prepared/load.tcl", "stored_script": stored}


def c_set_path():
    return S5 / "state" / "c-set.json"


def all_runs(root=None, c_set=None, rehearsal=False):
    """Ordered list of run specs. C is included only when c-set.json (written by finish) names its helpers."""
    H = {u: unit_helpers(u, root) for u in UNITS}
    al = [h for h in H[ALIGN[0]]["own"] if h["candidate_id"] == ALIGN[1]]
    if len(al) != 1:
        raise SystemExit("alignment helper %s/%s not found once" % ALIGN)
    al = al[0]
    b35 = H["bge-35"]["own"]
    if rehearsal:
        return [{"id": "X-35-all-60s", "group": "X", "unit": "bge-35", "set": "all six (rehearsal, final 60 s)",
                 "helpers": list(b35), "final_limit": REH_FINAL_LIMIT, "load_tcl": H["bge-35"]["load_tcl"]},
                {"id": "X-32-own-60s", "group": "X", "unit": "bge-32", "set": "own (rehearsal, final 60 s)",
                 "helpers": list(H["bge-32"]["own"]), "final_limit": REH_FINAL_LIMIT,
                 "load_tcl": H["bge-32"]["load_tcl"]}]
    runs = []

    def pair(group, u):
        own = H[u]["own"]
        if al["sha256"] in [h["sha256"] for h in own]:
            raise SystemExit("%s already holds the alignment helper text" % u)
        n = u.split("-")[1]
        runs.append({"id": "%s-%s-own" % (group, n), "group": group, "unit": u, "set": "own (%d)" % len(own),
                     "helpers": list(own), "final_limit": FINAL_LIMIT, "load_tcl": H[u]["load_tcl"]})
        runs.append({"id": "%s-%s-align" % (group, n), "group": group, "unit": u,
                     "set": "own (%d) + %s of bge-35" % (len(own), ALIGN[1]), "helpers": list(own) + [al],
                     "final_limit": FINAL_LIMIT, "load_tcl": H[u]["load_tcl"]})

    for u in A_UNITS:
        pair("A", u)
    runs.append({"id": "B-35-all", "group": "B", "unit": "bge-35", "set": "all six", "helpers": list(b35),
                 "final_limit": FINAL_LIMIT, "load_tcl": H["bge-35"]["load_tcl"]})
    for k, h in enumerate(b35, 1):
        runs.append({"id": "B-35-wo%d" % k, "group": "B", "unit": "bge-35", "set": "all but %s" % h["candidate_id"],
                     "left_out": h["candidate_id"], "helpers": [x for x in b35 if x is not h],
                     "final_limit": FINAL_LIMIT, "load_tcl": H["bge-35"]["load_tcl"]})
    for u in D_UNITS:
        pair("D", u)
    if c_set is None and c_set_path().exists():
        c_set = json.loads(c_set_path().read_text())
    if c_set and not c_set.get("skip") and c_set.get("helpers"):
        by = {h["candidate_id"]: h for h in b35}
        hs = [by[x] for x in c_set["helpers"]]
        runs.append({"id": "C-35-nec", "group": "C", "unit": "bge-35",
                     "set": "necessary alone: %s" % ", ".join(c_set["helpers"]), "helpers": hs,
                     "final_limit": FINAL_LIMIT, "load_tcl": H["bge-35"]["load_tcl"]})
    by35 = {h["candidate_id"]: h for h in b35}
    for u in E_UNITS:
        own = H[u]["own"]
        have = {h["sha256"]: h["candidate_id"] for h in own}
        add, dups = [], []
        for cid in E_ADD:
            h = by35[cid]
            if h["sha256"] in have:
                dups.append("%s of bge-35 = own %s (kept once)" % (cid, have[h["sha256"]]))
            else:
                add.append(h)
        label = "own (%d) + %s of bge-35" % (len(own), ", ".join(E_ADD))
        if dups:
            label += "; same text: " + "; ".join(dups)
        runs.append({"id": "E-%s" % u.split("-")[1], "group": "E", "unit": u, "set": label, "duplicates": dups,
                     "helpers": list(own) + add, "final_limit": FINAL_LIMIT, "load_tcl": H[u]["load_tcl"]})
    ids = [r["id"] for r in runs]
    if len(set(ids)) != len(ids):
        raise SystemExit("duplicate run ids")
    for r in runs:
        if len({h["sha256"] for h in r["helpers"]}) != len(r["helpers"]):
            raise SystemExit("%s: two helpers with the same text" % r["id"])
    return runs


# ---------------------------------------------------------------------------------------------------------- script
CF = r'''proc civ_cf_now {} {return [exec date +%s%3N]}
proc civ_cf_mark {mark args} {
    civ::emit [dict create event cf_mark mark $mark epoch_ms [civ_cf_now] {*}$args]
}
proc civ_cf_determined {args} {
    catch {
        set property [lindex $args 1]
        set record [dict create event cf_determined arguments $args property $property epoch_ms [civ_cf_now]]
        if {[catch {get_property_info $property} info]} {
            dict set record info_error $info
        } else {
            foreach key {status validity_status time engine trace_length} {
                if {[dict exists $info $key]} {dict set record $key [dict get $info $key]}
            }
        }
        civ::emit $record
    }
}
'''


def template_header(text):
    """Lines 2..14 of the stored bge-35 BH final (roster checks, no-cut check, h_rosters), byte for byte."""
    if shs(text) != TEMPLATE_SHA:
        raise SystemExit("template sha256 differs from the stored bge-35 final script")
    t = text.splitlines(True)
    if not t[0].startswith('source "') or not t[13].startswith(
            "civ::emit [dict create event h_rosters phase connected") or not t[10].startswith(
            "if {[llength [stopat -list -silent]]") or not t[14].startswith("assume -name civ_gh_cert_1 "):
        raise SystemExit("template header differs from the expected layout")
    return t[1:14]


def script_text(run, header):
    hs = run["helpers"]
    body = [CF, "set s5_t0 [civ_cf_now]\n", "civ::emit [dict create event cf_mark mark script_start epoch_ms $s5_t0]\n",
            'source "%s"\n' % run["load_tcl"]] + list(header)
    body.append("civ::emit [dict create event s5_run id %s helpers %d final_limit %d]\n"
                % (run["id"], len(hs), run["final_limit"]))
    for i, h in enumerate(hs, 1):
        body += ["assert -name s5_h%d {%s}\n" % (i, h["expression"]),
                 "set_prove_time_limit %ds\n" % HELPER_LIMIT,
                 "civ_cf_mark helper_start index %d id %s\n" % (i, h["candidate_id"]),
                 "civ::prove s5_h%d s5_helper\n" % i,
                 "set s5_st%d [get_property_info -list status s5_h%d]\n" % (i, i),
                 "civ_cf_mark helper_end index %d id %s status $s5_st%d\n" % (i, h["candidate_id"], i)]
    for i, h in enumerate(hs, 1):
        body.append("if {$s5_st%d eq {proven}} {assume -name s5_a%d {%s}}\n" % (i, i, h["expression"]))
    body += [
        "civ::emit [dict create event cti_rosters asserts [get_property_list -include {type assert}] assumes "
        "[get_property_list -include {type assume}]]\n",
        "set_prove_time_limit %ds\n" % run["final_limit"],
        "civ::emit [dict create event proof_policy purpose s5_final prove_time_limit [get_prove_time_limit] "
        "engine_mode [get_engine_mode]]\n",
        "civ_cf_mark prove_start\n",
        "set civ_reason [prove -property $original_targets -on_determined civ_cf_determined]\n",
        "civ_cf_mark prove_end result $civ_reason\n",
        "foreach civ_t $original_targets {civ::record $civ_t connected $civ_reason}\n",
        "report -json -file helper-native.json\n",
    ]
    text = "".join(body)
    if re.search(r"^\s*stopat ", text, re.M):
        raise SystemExit("stopat in script")
    return text


def watchdog(run):
    return run["final_limit"] + HELPER_LIMIT * len(run["helpers"]) + 300


def plan_doc(run, header, tool_sha, call_sha, civ_sha, base):
    text = script_text(run, header)
    return text, {
        "schema": "stage5-run-1", "id": run["id"], "tag": "s5-" + run["id"], "group": run["group"],
        "unit": run["unit"], "set": run["set"], "left_out": run.get("left_out"),
        "helpers": [{k: h[k] for k in ("unit", "candidate_id", "assume", "batch", "sha256", "source",
                                       "certificate_sha256")} for h in run["helpers"]],
        "helper_limit_s": HELPER_LIMIT, "final_limit_s": run["final_limit"], "watchdog_s": watchdog(run),
        "queue_timeout_s": QUEUE_TIMEOUT, "engine_jobs": JOBS, "worktree": WT, "worktree_head": COMMIT,
        "civ_tcl_sha256": civ_sha, "load_tcl": run["load_tcl"], "template": TEMPLATE_SRV,
        "template_sha256": TEMPLATE_SHA, "script": "%s/runs/%s/script.tcl" % (base, run["id"]),
        "script_sha256": shs(text), "tool_sha256": tool_sha, "call_sh_sha256": call_sha}


CALL_SH = r'''#!/bin/bash
# Stage 5: one native call (no model call). Usage: s5call.sh BASE RUN_ID TAG
# Refuses unless the script sha256 equals the plan, the worktree is the plan's commit and clean and civ.tcl is the
# plan's; refuses a second launch of the same tag (noclobber); runs civ.runner (shared gate) with --jobs from the plan.
set -u
BASE=$1; ID=$2; TAG=$3
FP=${CIV_SITE_ROOT:-$(cat ~/.civ_site_root 2>/dev/null || true)}
case "$FP" in /*) ;; *) echo "set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts" >&2; exit 2 ;; esac
P=$BASE/runs/$ID/plan.json
test -f "$P" || { echo "no plan $P"; exit 2; }
read S SHA WD JOBS HEAD CIVSHA WT QT < <(python3 -I -c "import json,sys;p=json.load(open(sys.argv[1]));print(p['script'],p['script_sha256'],p['watchdog_s'],p['engine_jobs'],p['worktree_head'],p['civ_tcl_sha256'],p['worktree'],p['queue_timeout_s'])" "$P")
[ "$(sha256sum "$S" | cut -c1-64)" = "$SHA" ] || { echo "script sha256 differs from plan; refusing"; exit 4; }
[ "$(git -C $WT rev-parse HEAD)" = "$HEAD" ] && [ -z "$(git -C $WT status --porcelain)" ] || { echo "worktree not $HEAD clean; refusing"; exit 5; }
[ "$(sha256sum $WT/support/civ.tcl | cut -c1-64)" = "$CIVSHA" ] || { echo "civ.tcl differs; refusing"; exit 5; }
mkdir -p $BASE/calls
C=$BASE/calls/$TAG
GATE=$(ls -a $FP/.jasper-run-slots | grep -vc '^\.')
START=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD0=$(cut -d' ' -f1-3 /proc/loadavg)
( set -C; echo "$START host=$(hostname) pid=$$ load=$LOAD0 gate=$GATE" > "$C.call.started" ) 2>/dev/null || { echo "already launched $TAG; refusing"; exit 3; }
source $FP/cadencerc >/dev/null 2>&1
export CIV_WORKSPACE_ROOT=$FP CIV_CILL_EXP=$FP/references/cill-exp
export CIV_SERV_RTL=$CIV_CILL_EXP/serv/rtl
cd $WT
# civ.runner.run with the native width read-back (opt-in in the core API, as the stored all-8 finals use it)
PYTHONPATH=$WT/src python3 -c 'import json, sys
from civ import runner
r = runner.run(sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4]), sys.argv[5], float(sys.argv[6]),
               width_readback=True)
print(json.dumps(r))
sys.exit(0 if r["outcome"] == "completed" else 1)' "$S" "stage5-$TAG" "$WD" "$JOBS" "$FP" "$QT" \
    > "$C.runner.out" 2> "$C.runner.err"
RC=$?
END=$(date -u +%Y-%m-%dT%H:%M:%SZ); LOAD1=$(cut -d' ' -f1-3 /proc/loadavg)
CLEAN=$(test -z "$(git -C $WT status --porcelain)" && echo yes || echo no)
python3 -I - "$C.call.json" "$TAG" "$(hostname)" "$START" "$END" "$LOAD0" "$LOAD1" "$GATE" "$RC" "$(git -C $WT rev-parse HEAD)" "$CLEAN" <<'EOF'
import json, sys
a = sys.argv[1:]
json.dump({"tag": a[1], "host": a[2], "start_utc": a[3], "end_utc": a[4], "load_start": a[5], "load_end": a[6],
           "gate_start": a[7], "runner_rc": int(a[8]), "worktree_head_end": a[9], "worktree_clean_end": a[10]},
          open(a[0], "w"), indent=1)
EOF
echo "done rc=$RC"
'''


# ------------------------------------------------------------------------------------------------------ server side
def srv_stage(bundle):
    """Write tools/plans/scripts that do not exist; refuse any differing existing file; cross-check helper texts."""
    out = {"written": [], "same": [], "problems": []}
    base = bundle["base"]
    tpl = read_text(TEMPLATE_SRV)
    if tpl is None or shs(tpl) != TEMPLATE_SHA:
        out["problems"].append("stored template missing or sha differs")
    # every helper text equals the assume line of the unit's stored final script (byte for byte)
    for u, rows in sorted(bundle["cross"].items()):
        txt = read_text(rows["stored_script"])
        if txt is None:
            out["problems"].append("%s: stored script missing" % u)
            continue
        lines = {}
        for l in txt.splitlines():
            m = re.match(r"^assume -name (civ_gh_cert_\d+) \{(.*)\}$", l)
            if m:
                lines[m.group(1)] = m.group(2)
        for h in rows["helpers"]:
            if shs(lines.get(h["assume"], "")) != h["sha256"]:
                out["problems"].append("%s %s: stored script line differs from the record" % (u, h["assume"]))
    # prepared trees byte-identical across units (load.tcl locates its files relative to itself)
    fps = {}
    for u, d in sorted(bundle["prepared"].items()):
        p = Path(d)
        if not p.is_dir():
            out["problems"].append("%s: prepared tree missing" % u)
            continue
        fps[u] = shs(json.dumps(sorted((str(f.relative_to(p)), sha_file(f)) for f in p.rglob("*") if f.is_file())))
    out["prepared_fingerprints"] = fps
    if len(set(fps.values())) > 1:
        out["problems"].append("prepared trees differ between units")
    if out["problems"]:
        return out
    def started(prefix):
        d = SA + "/calls"
        return [f for f in os.listdir(d) if f.startswith(prefix) and f.endswith(".call.started")] if os.path.isdir(d) else []

    for path, content in bundle["files"]:
        p = Path(path)
        if p.exists():
            if p.read_text() == content:
                out["same"].append(path)
                continue
            # a staged file may be replaced only while nothing registered has been launched from it
            m = re.match(r"^%s/runs/([^/]+)/" % re.escape(SA), path)
            if path == SA + "/tools/s5_replay.py" and started("s5-"):
                # registered calls exist: the staged tool stays; this version is kept beside it under its sha256
                vp = Path("%s/tools/s5_replay.%s.py" % (SA, shs(content)[:12]))
                if vp.exists() and vp.read_text() == content:
                    out["same"].append(str(vp))
                else:
                    vp.write_text(content)
                    out["written"].append(str(vp))
                out["tool_versioned"] = str(vp)
                continue
            if path.startswith(SA + "/tools/") and started("s5-"):
                out["problems"].append("%s differs and registered calls exist; refusing" % path)
                continue
            if m and started("s5-%s." % m.group(1)) + started("s5-%s-r2." % m.group(1)):
                out["problems"].append("%s differs and its run has been launched; refusing" % path)
                continue
            out["replaced"] = out.get("replaced", []) + [path]
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(content)
        os.replace(str(tmp), str(p))
        if path.endswith(".sh"):
            os.chmod(str(p), 0o755)
        out["written"].append(path)
    return out


def proc_cmdline(pid):
    try:
        return Path("/proc/%d/cmdline" % int(pid)).read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except (OSError, ValueError):
        return None


def parse_started(txt):
    d = {}
    for tok in (txt or "").split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            d[k] = v
    if txt and txt.split():
        d["utc"] = txt.split()[0]
    return d


def srv_state(base):
    """Gate count, this host's load, and per tag: started / ended / pid alive (on this host, by command line)."""
    host = os.uname()[1]
    gate = len([x for x in os.listdir(FP + "/.jasper-run-slots") if not x.startswith(".")])
    load = float(open("/proc/loadavg").read().split()[0])
    tags = {}
    cd = base + "/calls"
    for f in sorted(os.listdir(cd)) if os.path.isdir(cd) else []:
        if not f.endswith(".call.started"):
            continue
        tag = f[:-len(".call.started")]
        st = parse_started(read_text(cd + "/" + f))
        row = {"started": st.get("utc"), "host": st.get("host"), "pid": st.get("pid"),
               "ended": os.path.exists(cd + "/" + tag + ".call.json")}
        if not row["ended"] and st.get("host") == host:
            cl = proc_cmdline(st.get("pid"))
            row["alive"] = bool(cl) and "s5call.sh" in cl and (" %s" % tag) in cl
        tags[tag] = row
    runs = sorted(os.listdir(base + "/runs")) if os.path.isdir(base + "/runs") else []
    return {"host": host, "gate": gate, "load1": load, "tags": tags, "staged": runs}


def parse_events(ev, n_helpers, helper_prefix="s5_", final_purpose="s5_final"):
    """Times and rosters from a run's events.jsonl rows (list of dicts)."""
    marks = {}
    for e in ev:
        if e.get("event") == "cf_mark" and "index" not in e and e.get("mark") not in marks:
            marks[e.get("mark")] = float(e["epoch_ms"]) / 1000.0
    hstart = {int(e["index"]): float(e["epoch_ms"]) / 1000.0 for e in ev
              if e.get("event") == "cf_mark" and e.get("mark") == "helper_start"}
    helpers = []
    for e in ev:
        if e.get("event") == "cf_mark" and e.get("mark") == "helper_end":
            i = int(e["index"])
            t = float(e["epoch_ms"]) / 1000.0
            helpers.append({"index": i, "id": e.get("id") or e.get("source"), "status": e.get("status"),
                            "s": round(t - hstart.get(i, t), 2)})
    ro = [e for e in ev if e.get("event") == "cti_rosters"]
    assumes = [a.split("::")[-1] for a in (ro[-1]["assumes"].split() if ro else [])]
    asserts = [a.split("::")[-1] for a in (ro[-1]["asserts"].split() if ro else [])]
    pol = [e for e in ev if e.get("event") == "proof_policy" and e.get("purpose") == final_purpose]
    st, jt = {}, {}
    for e in ev:
        if e.get("event") == "property":
            for q, k in PROPS.items():
                if q in str(e.get("property", "")):
                    st[k], jt[k] = e.get("status"), e.get("time")
    det = {}
    for e in ev:
        if e.get("event") == "cf_determined":
            for q, k in PROPS.items():
                if q in str(e.get("property", "")) and k not in det:
                    det[k] = {"status": e.get("status"), "epoch": float(e["epoch_ms"]) / 1000.0}
    res = {}
    for k in ("RD", "PC"):
        x = {"status": st.get(k), "proved": st.get(k) == "proven", "jasper_s": jt.get(k)}
        if k in det and "prove_start" in marks:
            x["final_s"] = round(det[k]["epoch"] - marks["prove_start"], 2)
        if k in det and "script_start" in marks:
            x["session_s"] = round(det[k]["epoch"] - marks["script_start"], 2)
        res[k] = x
    return {"marks": marks, "helpers": helpers, "assumes": assumes, "asserts": asserts,
            "final_limit": pol[-1].get("prove_time_limit") if pol else None, "result": res,
            "helper_phase_s": round(marks["prove_start"] - marks["script_start"], 2)
            if "prove_start" in marks and "script_start" in marks else None}


def audit(base, rid, tag):
    """Validity of one ended run (PROTOCOL: 8 engine jobs, helper set as planned) and its outcome."""
    plan = json.loads(Path(base, "runs", rid, "plan.json").read_text())
    C = "%s/calls/%s" % (base, tag)
    r = {"id": rid, "tag": tag, "unit": plan["unit"], "set": plan["set"], "valid": False, "notes": [],
         "planned_helpers": [h["candidate_id"] for h in plan["helpers"]], "final_limit_s": plan["final_limit_s"]}
    n = r["notes"]
    if not os.path.exists(C + ".call.json"):
        n.append("not ended")
        return r
    call = json.loads(Path(C + ".call.json").read_text())
    r["call"] = call
    r["started"] = parse_started(read_text(C + ".call.started"))
    try:
        res = json.loads((read_text(C + ".runner.out") or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        res = None
    if not res or not res.get("run_dir"):
        n.append("no runner result")
        return r
    r["runner_outcome"], r["runner_rc"] = res.get("outcome"), res.get("returncode")
    if res.get("outcome") != "completed" or res.get("returncode") != 0 or call.get("runner_rc") != 0:
        n.append("runner outcome %s rc %s call rc %s" % (res.get("outcome"), res.get("returncode"),
                                                        call.get("runner_rc")))
    if call.get("worktree_head_end") != plan["worktree_head"] or call.get("worktree_clean_end") != "yes":
        n.append("worktree head/clean at end differs")
    rd = Path(res["run_dir"])
    r["run_dir"] = str(rd)
    try:
        man = json.loads((rd / "manifest.json").read_text())
    except (OSError, ValueError):
        n.append("no manifest")
        return r
    r["queue_s"] = round(float(man.get("queue_seconds") or 0.0), 2)
    if man.get("script_sha256") != plan["script_sha256"] or man.get("script") != plan["script"]:
        n.append("manifest script differs from plan")
    if man.get("width_readback") != "width-readback.txt":
        n.append("manifest has no width_readback")
    if man.get("engine_jobs") != JOBS:
        n.append("manifest engine_jobs %s" % man.get("engine_jobs"))
    width = {"script": "set ::civ::engine_jobs %d" % JOBS in (read_text(rd / "launch.tcl") or "")}
    if not width["script"]:
        n.append("launch.tcl does not set engine_jobs %d" % JOBS)
    rb = [l.split() for l in (read_text(rd / "width-readback.txt") or "").splitlines() if l.strip()]
    rbd = {x[0]: dict(t.split("=", 1) for t in x[1:] if "=" in t) for x in rb if x}
    width["readback"] = rbd
    want = {"requested": str(JOBS), "max_jobs": str(JOBS), "max_local_jobs": str(JOBS)}
    for at in ("at=start", "at=end"):
        if rbd.get(at) != want:
            n.append("width readback %s %s" % (at, rbd.get(at)))
    con = read_text(rd / "console.log") or ""
    vals = re.findall(r"^\s*proofgrid_max_jobs\s*=\s*(\S+)", con, re.M)
    width["console_proofgrid_max_jobs"] = sorted(set(vals))
    if not vals or any(v != str(JOBS) for v in vals):
        n.append("console proofgrid_max_jobs %s" % sorted(set(vals)))
    r["width"] = width
    try:
        srcs = json.loads((rd / "sources.json").read_text())
        if [v for k, v in srcs.items() if k.endswith("/support/civ.tcl")] != [plan["civ_tcl_sha256"]]:
            n.append("civ.tcl sha256 differs")
    except (OSError, ValueError):
        n.append("no sources.json")
    p = parse_events(jl(rd / "events.jsonl"), len(plan["helpers"]))
    r["helpers"] = p["helpers"]
    if [(h["index"], h["id"]) for h in p["helpers"]] != list(
            enumerate([h["candidate_id"] for h in plan["helpers"]], 1)):
        n.append("helper events do not match the planned helpers in order")
    proven = [h["index"] for h in p["helpers"] if h["status"] == "proven"]
    r["helpers_proved"] = [h["id"] for h in p["helpers"] if h["status"] == "proven"]
    r["helpers_not"] = [(h["id"], h["status"]) for h in p["helpers"] if h["status"] != "proven"]
    s5a = sorted(a for a in p["assumes"] if a.startswith("s5_"))
    if sorted("s5_a%d" % i for i in proven) != s5a or len(p["assumes"]) - len(s5a) != ENV_ASSUMES or \
            [a for a in p["assumes"] if a.startswith("civ_")]:
        n.append("final assume roster differs from proved helpers + %d environment assumptions" % ENV_ASSUMES)
    s5h = sorted(a for a in p["asserts"] if a.startswith("s5_"))
    if s5h != sorted("s5_h%d" % i for i in range(1, len(plan["helpers"]) + 1)) or \
            len(p["asserts"]) - len(s5h) != 2:
        n.append("assert roster differs from the planned helpers + 2 originals")
    if p["final_limit"] != "%ds" % plan["final_limit_s"]:
        n.append("final proof limit %s" % p["final_limit"])
    r["result"], r["helper_phase_s"] = p["result"], p["helper_phase_s"]
    for k in ("RD", "PC"):
        x = p["result"][k]
        if x["status"] is None:
            n.append("no property event for %s" % k)
        if x["proved"] and "session_s" not in x:
            n.append("%s proven but no determination stamp" % k)
    r["valid"] = not n
    return r


def srv_collect(base):
    out = []
    rd = base + "/runs"
    cd = base + "/calls"
    for rid in sorted(os.listdir(rd)) if os.path.isdir(rd) else []:
        for tag in ("s5-" + rid, "s5-" + rid + "-r2"):
            if os.path.exists("%s/%s.call.started" % (cd, tag)):
                out.append(audit(base, rid, tag))
    return {"base": base, "audits": out, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


# ------------------------------------------------------------------------------------------------------- local side
def ssh(host, cmd, stdin=None, timeout=600):
    r = subprocess.run(SSH + [host, cmd], input=stdin, capture_output=True, text=True, timeout=timeout)
    return r


def ssh_json(host, cmd, stdin=None, timeout=600):
    r = ssh(host, cmd, stdin, timeout)
    if r.returncode != 0:
        raise SystemExit("ssh %s rc %d: %s" % (host, r.returncode, (r.stderr or r.stdout)[-800:]))
    return json.loads(r.stdout.strip().splitlines()[-1])


def srv_tool(base_flag=False, rehearsal=False):
    return "python3 -I %s/tools/s5_replay.py" % SA


def base_of(rehearsal):
    return SA_REH if rehearsal else SA


def local_dirs():
    for d in ("tools", "logs", "checks", "state"):
        (S5 / d).mkdir(exist_ok=True)


def cmd_plan(args):
    runs = all_runs(rehearsal=args.rehearsal)
    H = {u: unit_helpers(u) for u in UNITS}
    doc = {"units": {}, "runs": []}
    for u, h in H.items():
        doc["units"][u] = {"own": [x["candidate_id"] for x in h["own"]], "outcome": h["outcome"],
                           "excluded": [{"candidate_id": x["candidate_id"], "why": x["why"]} for x in h["excluded"]],
                           "not_certified": h["not_certified"]}
    for r in runs:
        doc["runs"].append({"id": r["id"], "unit": r["unit"], "set": r["set"], "n": len(r["helpers"]),
                            "final_limit_s": r["final_limit"],
                            "helpers": [{"id": h["candidate_id"], "from": h["unit"], "source": h["source"],
                                         "sha256": h["sha256"]} for h in r["helpers"]]})
    if not args.rehearsal:
        c = json.loads(c_set_path().read_text()) if c_set_path().exists() else None
        doc["C"] = c or "derived by finish after B (helpers whose removal left RD or PC unproved), then staged"
        doc["registered"] = len([r for r in runs if r["group"] in "ABD"]) + 1
        doc["follow_up_E"] = len([r for r in runs if r["group"] == "E"])
    if args.json:
        print(json.dumps(doc, indent=1))
        return
    for u, d in doc["units"].items():
        print("%s (%s): own %d %s" % (u, d["outcome"], len(d["own"]), ", ".join(d["own"])))
        for x in d["excluded"]:
            print("    excluded: %s (%s)" % (x["candidate_id"], x["why"]))
        for x in d["not_certified"]:
            print("    never certified: %s (round %s, direct %s)" % (x["candidate_id"], x["round"], x["direct"]))
    print()
    for r in doc["runs"]:
        print("%-12s %-7s %2d helpers  %s" % (r["id"], r["unit"], r["n"], r["set"]))
        for h in r["helpers"]:
            print("      %-40s %s  %s" % ("%s/%s" % (h["from"], h["id"]), h["sha256"][:16], h["source"]))
    if not args.rehearsal:
        print("\nC-35-nec: %s" % (doc["C"] if isinstance(doc["C"], str) else json.dumps(doc["C"])))
        print("registered runs: %d (A 8, B 7, C 1, D 6); follow-up set E (Addendum 2): %d" % (
            doc["registered"], doc["follow_up_E"]))


def build_bundle(runs, header, civ_sha, base):
    tool = Path(__file__).read_text()
    tool_sha, call_sha = shs(tool), shs(CALL_SH)
    files = [(SA + "/tools/s5_replay.py", tool), (SA + "/tools/s5call.sh", CALL_SH)]
    plans = {}
    for r in runs:
        text, plan = plan_doc(r, header, tool_sha, call_sha, civ_sha, base)
        files.append(("%s/runs/%s/script.tcl" % (base, r["id"]), text))
        files.append(("%s/runs/%s/plan.json" % (base, r["id"]), json.dumps(plan, indent=1, sort_keys=True) + "\n"))
        plans[r["id"]] = plan
    cross = {}
    for r in runs:
        for h in r["helpers"]:
            row = cross.setdefault(h["unit"], {"stored_script": h["stored_script"], "helpers": []})
            if h["assume"] not in [x["assume"] for x in row["helpers"]]:
                row["helpers"].append({"assume": h["assume"], "sha256": h["sha256"]})
    prepared = {u: s + "/job/prepared" for u, (_, s) in UNITS.items()}
    return {"base": base, "files": files, "cross": cross, "prepared": prepared}, plans


def to_stage(runs, staged, only=None):
    """Runs to stage: those not staged yet (a staged run's files are never rewritten); `only` = ids or set names."""
    sel = expand(only, [r["id"] for r in runs]) if only else [r["id"] for r in runs]
    return [r for r in runs if r["id"] in sel and r["id"] not in staged], sorted(i for i in sel if i in staged)


def expand(names, ids):
    """Run ids from ids and set names (A, B, C, D, E), in the order of `ids`."""
    out = []
    for n in names:
        got = [i for i in ids if i.startswith(n + "-")] if n in SETS else [i for i in ids if i == n]
        if not got:
            raise SystemExit("unknown, not staged or empty: %s" % n)
        out += [g for g in got if g not in out]
    return out


def cmd_preflight(args):
    local_dirs()
    host = args.host
    base = base_of(args.rehearsal)
    rep = {"utc": now_utc(), "host": host, "base": base, "checks": {}}
    q = shlex.quote
    probe = ("set -e; cd %s; echo head=$(git rev-parse HEAD); echo dirty=$(git status --porcelain | wc -l); "
             "echo civ=$(sha256sum support/civ.tcl | cut -c1-64); echo gate=$(ls -a %s/.jasper-run-slots | grep -vc '^\\.'); "
             "echo tpl=$(sha256sum %s | cut -c1-64); echo py=$(python3 -c 'import sys;print(sys.version.split()[0])'); "
             "echo setsid=$(command -v setsid); echo host=$(hostname)" % (q(WT), q(FP), q(TEMPLATE_SRV)))
    r = ssh(host, "bash -c " + q(probe), timeout=120)
    kv = dict(l.split("=", 1) for l in r.stdout.split("\n") if "=" in l)
    rep["checks"]["ssh_rc"] = r.returncode
    rep["checks"]["probe"] = kv
    problems = []
    if r.returncode != 0:
        problems.append("ssh/probe rc %d: %s" % (r.returncode, r.stderr[-400:]))
    if kv.get("head") != COMMIT or kv.get("dirty") != "0":
        problems.append("worktree not %s clean: %s / %s" % (COMMIT[:7], kv.get("head"), kv.get("dirty")))
    if kv.get("tpl") != TEMPLATE_SHA:
        problems.append("stored template sha differs")
    if not kv.get("gate", "").isdigit():
        problems.append("gate not readable")
    if problems:
        rep["problems"] = problems
        print(json.dumps(rep, indent=1))
        raise SystemExit(2)
    tpl_local = S5 / "state" / "template-bge35-final.tcl"
    if not tpl_local.exists():
        t = ssh(host, "cat " + q(TEMPLATE_SRV), timeout=120)
        if t.returncode != 0 or shs(t.stdout) != TEMPLATE_SHA:
            raise SystemExit("template fetch failed or sha differs")
        tpl_local.write_text(t.stdout)
    header = template_header(tpl_local.read_text())
    runs = all_runs(rehearsal=args.rehearsal)
    srv = ssh_json(host, "%s _srv-state --base %s" % (srv_tool(), q(base)), timeout=120) if not args.restage_all \
        else {"staged": []}
    runs, kept = to_stage(runs, srv.get("staged", []), args.runs)
    rep["already_staged_untouched"] = kept
    bundle, plans = build_bundle(runs, header, kv["civ"], base)
    st = ssh_json(host, "mkdir -p %s/tools && cat > %s/tools/.s5_stage_tool.py && python3 -I %s/tools/.s5_stage_tool.py "
                  "_srv-stage" % (q(SA), q(SA), q(SA)),
                  stdin=Path(__file__).read_text() + "\n#BUNDLE " + json.dumps(bundle) + "\n", timeout=600)
    rep["stage"] = {k: v for k, v in st.items() if k != "same"}
    rep["stage"]["same_n"] = len(st.get("same", []))
    rep["runs_staged"] = sorted(plans)
    rep["script_sha256"] = {k: v["script_sha256"][:16] for k, v in plans.items()}
    name = "preflight-rehearsal" if args.rehearsal else "preflight"
    (S5 / "state" / ("%s-%s.json" % (name, rep["utc"].replace(":", "")))).write_text(json.dumps(rep, indent=1) + "\n")
    print(json.dumps(rep, indent=1))
    if st.get("problems"):
        raise SystemExit(3)


def poll(hosts, base):
    out = {}
    for h in hosts:
        try:
            out[h] = ssh_json(h, "%s _srv-state --base %s" % (srv_tool(), shlex.quote(base)), timeout=120)
        except (SystemExit, subprocess.TimeoutExpired, ValueError, IndexError) as e:
            out[h] = {"error": str(e)[:300]}
    return out


def merge_state(polled):
    """tag -> row; alive is taken from the poll of the host the call runs on."""
    tags, gate = {}, None
    for h, s in polled.items():
        if "error" in s:
            continue
        gate = s["gate"] if gate is None else max(gate, s["gate"])
        for t, row in s["tags"].items():
            cur = tags.setdefault(t, dict(row))
            if "alive" in row:
                cur["alive"] = row["alive"]
    return tags, gate


def short(h):
    return (h or "").split(".")[0]


def choose_host(polled, tags, hosts, per_host, load_max):
    running = {}
    for t, row in tags.items():
        if not row["ended"]:
            running[short(row["host"])] = running.get(short(row["host"]), 0) + 1
    ok = []
    for h in hosts:
        s = polled.get(h) or {}
        if "error" in s or s.get("load1") is None:
            continue
        if running.get(short(s["host"]), 0) >= per_host or s["load1"] > load_max:
            continue
        ok.append((s["load1"], h))
    return sorted(ok)[0][1] if ok else None


def launch_decision(want, tags, gate, max_ours, gate_limit):
    """Next run id to launch, or None, or 'done'."""
    ours = [t for t, r in tags.items() if not r["ended"]]
    left = [rid for rid, tag in want if tag not in tags]
    if not left:
        return "done" if not ours else None
    if len(ours) >= max_ours or gate is None or gate >= gate_limit:
        return None
    return left[0]


def cmd_run(args):
    local_dirs()
    base = base_of(args.rehearsal)
    hosts = args.hosts.split(",")
    max_ours = min(args.max, 2 if args.rehearsal else 8)
    staged = poll(hosts[:1], base)[hosts[0]]
    if "error" in staged:
        raise SystemExit("cannot read the server state: %s" % staged["error"])
    ids = expand(args.runs, staged["staged"]) if args.runs else \
        [r for r in staged["staged"] if (r.startswith("X-") if args.rehearsal else r[0] in "ABD")]
    for rid in ids:
        if rid not in staged["staged"]:
            raise SystemExit("%s is not staged (run preflight%s)" % (rid, " --rehearsal" if args.rehearsal else ""))
        if args.rehearsal != rid.startswith("X-"):
            raise SystemExit("%s does not belong to this mode" % rid)
    want = [(rid, "s5-%s%s" % (rid, "-r2" if args.repeat else "")) for rid in ids]
    if args.repeat:
        audits = {a["tag"]: a for a in ssh_json(hosts[0], "%s _srv-collect --base %s" % (srv_tool(), shlex.quote(base)),
                                                timeout=600)["audits"]}
        for rid, _ in want:
            a = audits.get("s5-" + rid)
            if not a or a["notes"] == ["not ended"] or a["valid"]:
                raise SystemExit("%s: a repeat needs an ended first attempt that is invalid" % rid)
    log = S5 / "logs" / ("run-%s%s.log" % ("rehearsal-" if args.rehearsal else "", now_utc().replace(":", "")))
    say = lambda m: (log.open("a").write("%s %s\n" % (now_utc(), m)), print(m, flush=True))
    say("run base=%s ids=%s max=%d hosts=%s per_host=%d gate_limit=%d" % (base, ids, max_ours, hosts, args.per_host,
                                                                           args.gate_limit))
    dead_seen = {}
    while True:
        polled = poll(hosts, base)
        tags, gate = merge_state(polled)
        for t, row in tags.items():
            if not row["ended"] and row.get("alive") is False:
                dead_seen[t] = dead_seen.get(t, 0) + 1
                if dead_seen[t] == 3:
                    say("WARNING %s: process not alive and no call.json (cut); finish will mark it invalid" % t)
        cut = {t for t, c in dead_seen.items() if c >= 3}
        live = {t: r for t, r in tags.items() if t not in cut}
        nxt = launch_decision(want, live, gate, max_ours, args.gate_limit)
        if nxt == "done":
            say("all requested runs ended (cut: %s)" % sorted(cut))
            break
        if nxt:
            h = choose_host(polled, live, hosts, args.per_host, args.load_max)
            if h:
                tag = dict(want)[nxt]
                cmd = ("mkdir -p {b}/logs && cd / && (setsid nohup bash {t}/tools/s5call.sh {b} {i} {g} </dev/null "
                       ">{b}/logs/{g}.out 2>&1 &) ; echo launched").format(b=shlex.quote(base), t=shlex.quote(SA),
                                                                         i=shlex.quote(nxt), g=shlex.quote(tag))
                if args.dry:
                    say("DRY would launch %s on %s: %s" % (nxt, h, cmd))
                    want = [w for w in want if w[0] != nxt]
                    continue
                r = ssh(h, cmd, timeout=120)
                say("launch %s on %s rc=%d %s gate=%s" % (tag, h, r.returncode, r.stdout.strip()[-80:], gate))
                with (S5 / "state" / "launches.jsonl").open("a") as f:
                    f.write(json.dumps({"utc": now_utc(), "tag": tag, "host": h, "rc": r.returncode, "gate": gate,
                                        "base": base}) + "\n")
                for _ in range(12):  # wait for the call to register before the next decision
                    time.sleep(5)
                    s = poll([h], base)[h]
                    if "error" not in s and tag in s["tags"]:
                        break
                else:
                    say("WARNING %s: no call.started after 60 s (see %s/logs/%s.out)" % (tag, base, tag))
                    want = [w for w in want if w[0] != nxt]
                continue
        time.sleep(args.poll)


def cmd_status(args):
    base = base_of(args.rehearsal)
    hosts = args.hosts.split(",")
    polled = poll(hosts, base)
    tags, gate = merge_state(polled)
    staged = next((s["staged"] for s in polled.values() if "staged" in s), [])
    print("utc %s  gate %s  loads %s" % (now_utc(), gate, {h: s.get("load1", s.get("error")) for h, s in polled.items()}))
    for rid in staged:
        for tag in ("s5-" + rid, "s5-" + rid + "-r2"):
            row = tags.get(tag)
            if row is None:
                if tag.endswith("-r2"):
                    continue
                print("%-14s staged, not launched" % rid)
            elif row["ended"]:
                print("%-14s %s ended (started %s on %s)" % (rid, tag, row["started"], short(row["host"])))
            else:
                print("%-14s %s RUNNING on %s pid %s alive=%s (started %s)" % (rid, tag, short(row["host"]), row["pid"],
                                                                         row.get("alive"), row["started"]))


def fmt_s(x, limit):
    if x.get("proved"):
        return "%.1f" % x["session_s"] if x.get("session_s") is not None else "proved (no stamp)"
    if x.get("status") in (None, ""):
        return "—"
    if x.get("status") == "cex":
        return "violated"
    return "not proved in %d s" % limit


def table_rows(by, order):
    rows = ["| Run | Unit | Helper set | Helpers proved / not | RD s | PC s | Gate wait s | Valid |",
            "|---|---|---|---|---|---|---|---|"]
    for rid in order:
        a = by.get(rid)
        if a is None:
            continue
        hp = "%d / %d" % (len(a.get("helpers_proved", [])), len(a.get("helpers_not", [])))
        if a.get("helpers_not"):
            hp += " (not: %s)" % ", ".join("%s %s" % x for x in a["helpers_not"])
        lim = a.get("final_limit_s", FINAL_LIMIT)
        res = a.get("result") or {"RD": {}, "PC": {}}
        v = "yes" if a["valid"] else "NO: %s" % "; ".join(a["notes"])
        if a.get("attempt") == 2:
            v += " (repeat; first attempt invalid)"
        rows.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            rid, a["unit"], a["set"], hp, fmt_s(res["RD"], lim), fmt_s(res["PC"], lim),
            a.get("queue_s", "—"), v))
    return rows


def derive_c(audits_by_id):
    """C = helpers of bge-35 whose removal left RD or PC unproved (B-35-wo<k>); skipped if none or all."""
    need = ["B-35-all"] + ["B-35-wo%d" % k for k in range(1, 7)]
    miss = [i for i in need if i not in audits_by_id or not audits_by_id[i]["valid"]]
    if miss:
        return {"ready": False, "why": "B runs not valid yet: %s" % miss}
    nec = []
    for k in range(1, 7):
        a = audits_by_id["B-35-wo%d" % k]
        if not (a["result"]["RD"]["proved"] and a["result"]["PC"]["proved"]):
            nec.append(a["set"].replace("all but ", ""))
    full = audits_by_id["B-35-all"]["result"]
    doc = {"ready": True, "helpers": nec, "b_all_proves_both": full["RD"]["proved"] and full["PC"]["proved"]}
    if not nec or len(nec) == 6:
        doc.update(skip=True, why="B finds %s helper necessary" % ("no" if not nec else "every"))
    else:
        doc["skip"] = False
    return doc


def cmd_finish(args):
    local_dirs()
    base = base_of(args.rehearsal)
    doc = ssh_json(args.host, "%s _srv-collect --base %s" % (srv_tool(), shlex.quote(base)), timeout=900)
    by = {}
    for a in doc["audits"]:
        prev = by.get(a["id"])
        a["attempt"] = 2 if a["tag"].endswith("-r2") else 1
        if prev is None or a["attempt"] == 2:
            if prev is not None:
                a["first_attempt"] = {"tag": prev["tag"], "valid": prev["valid"], "notes": prev["notes"]}
            by[a["id"]] = a
    order = [r["id"] for r in all_runs(rehearsal=args.rehearsal)]
    order += [i for i in by if i not in order]
    rows = table_rows(by, order)
    pre = "rehearsal-" if args.rehearsal else "s5-"
    note = ("\nTimes: seconds of the Jasper session from its start (script_start mark) to the property's "
            "determination stamp; the helper proofs (alone, 60 s each) come first in the session. "
            "Final-proof seconds (from prove_start) and Jasper's own times are in %sresults.json.\n" % pre)
    (S5 / "checks" / ("%stable.md" % pre)).write_text("\n".join(rows) + "\n" + note)
    out = {"utc": now_utc(), "base": base, "audits": by}
    if not args.rehearsal:
        c = derive_c(by)
        out["C"] = c
        if c.get("ready"):
            (S5 / "state").mkdir(exist_ok=True)
            if not c_set_path().exists():
                c_set_path().write_text(json.dumps(c, indent=1) + "\n")
            elif json.loads(c_set_path().read_text()).get("helpers") != c.get("helpers"):
                print("WARNING: state/c-set.json differs from the derivation now; not overwritten")
    (S5 / "checks" / ("%sresults.json" % pre)).write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print("\n".join(rows))
    print(note)
    if not args.rehearsal:
        c = out["C"]
        if not c.get("ready"):
            print("C: %s" % c["why"])
        elif c.get("skip"):
            print("C: skipped — %s" % c["why"])
        elif "C-35-nec" not in by:
            here = shlex.quote(str(Path(__file__).resolve()))
            print("C: necessary helpers %s. Stage and launch it with:\n  python3 %s preflight\n  python3 %s run C-35-nec"
                  "\n  python3 %s finish" % (c["helpers"], here, here, here))


# -------------------------------------------------------------------------------------------------------------- main
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "_srv-stage":
        txt = Path(__file__).read_text()
        tag = "\n#BUNDLE "
        bundle = json.loads(txt[txt.rindex(tag) + len(tag):])
        print(json.dumps(srv_stage(bundle)))
        return
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("verb")
    ap.add_argument("runs", nargs="*")
    ap.add_argument("--rehearsal", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--host", default="eda-3")
    ap.add_argument("--hosts", default="eda-1,eda-2,eda-3,eda-4")
    ap.add_argument("--max", type=int, default=8)
    ap.add_argument("--per-host", type=int, default=2)
    ap.add_argument("--gate-limit", type=int, default=9)
    ap.add_argument("--load-max", type=float, default=24.0)
    ap.add_argument("--poll", type=float, default=20.0)
    ap.add_argument("--repeat", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--base")
    ap.add_argument("--restage-all", action="store_true", help="preflight: offer every run's files again (refused "
                    "for any run already launched)")
    a = ap.parse_args(argv)
    if a.verb == "_srv-state":
        print(json.dumps(srv_state(a.base)))
    elif a.verb == "_srv-collect":
        print(json.dumps(srv_collect(a.base)))
    elif a.verb == "_srv-events":
        print(json.dumps(parse_events(jl(a.runs[0]), int(a.runs[1]) if len(a.runs) > 1 else 0,
                                      final_purpose=a.runs[2] if len(a.runs) > 2 else "s5_final"), indent=1))
    elif a.verb == "plan":
        cmd_plan(a)
    elif a.verb == "preflight":
        cmd_preflight(a)
    elif a.verb == "run":
        cmd_run(a)
    elif a.verb == "status":
        cmd_status(a)
    elif a.verb == "finish":
        cmd_finish(a)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
