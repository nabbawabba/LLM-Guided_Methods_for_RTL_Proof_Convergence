"""Stage Z reader (zero Jasper): first vs second B0 run at nominal 1,800 s, 8 jobs, for seven cases.

Usage: python3 -B stage-z/tools/zb0_show.py --ssh-host eda-N [--json]

Sources (read-only, one ssh):
  first run   srai jalr sw bge: stage-g1/b0-1800/serv_insn_<c>, stage-g1/b0-1800-calls/<c>
              andi sb slt:      stage-u/b0-1800/serv_insn_<c>,  stage-u/b0-1800-calls/<c>
  second run  stage-z/b0-1800-r2/serv_insn_<c>, stage-z/b0-1800-r2-calls/<c>
Elapsed time per original target = b0.json classification.targets.<target>.determined_seconds_from_anchor
(b0_determined epoch - run-start anchor, the B0 entry's own field; the same field the first-run numbers were quoted
from). Not Jasper's engine-local `time`. A target without a determination shows its label (e.g. censored_at_deadline).
"""
import argparse, json, os, subprocess, sys

try:
    SITE_ROOT = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    SITE_ROOT = ""
if not SITE_ROOT.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = SITE_ROOT + "/artifacts/boundary-rfram-20261201"
CASES = ["srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
TARGETS = {"o_rd_wdata_match": "RD", "o_pc_wdata_match": "PC"}


def areas(c):
    first = "stage-u" if c in ("andi", "sb", "slt") else "stage-g1"
    return {"first": (f"{A}/{first}/b0-1800/serv_insn_{c}", f"{A}/{first}/b0-1800-calls/{c}"),
            "second": (f"{A}/stage-z/b0-1800-r2/serv_insn_{c}", f"{A}/stage-z/b0-1800-r2-calls/{c}")}


def fetch(host):
    parts = []
    for c in CASES:
        for run, (out, calls) in areas(c).items():
            for name, path in (("b0", out + "/b0.json"), ("call", calls + "/call.json"),
                               ("started", calls + "/call.started"), ("audit", calls + "/audit.out")):
                parts.append(f"echo '@@{c} {run} {name}'; cat {path} 2>/dev/null; echo")
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host, "; ".join(parts)],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0 and "@@" not in r.stdout:
        sys.exit(f"ssh {host} failed: {r.stderr.strip()}")
    blobs, key = {}, None
    for line in r.stdout.splitlines():
        if line.startswith("@@"):
            key = tuple(line[2:].split())
            blobs[key] = []
        elif key:
            blobs[key].append(line)
    return {k: "\n".join(v).strip() for k, v in blobs.items()}


def loads(s):
    try:
        return json.loads(s) if s else None
    except ValueError:
        return None


def row(blobs, c, run):
    b0, call = loads(blobs.get((c, run, "b0"))), loads(blobs.get((c, run, "call")))
    audit = loads((blobs.get((c, run, "audit")) or "").splitlines()[-1] if blobs.get((c, run, "audit")) else "")
    started = blobs.get((c, run, "started")) or None
    rec = {"case": c, "run": run, "state": "absent", "host": None, "start_utc": None, "end_utc": None,
           "worktree_head": None, "rc": None, "audit_rc": None, "audit_status": None,
           "classification_matches": None, "status": None, "case_label": None, "targets": {}}
    if started:
        rec["state"] = "running_or_interrupted"
        f = started.split()
        rec["start_utc"], rec["host"] = f[0], (f[1] if len(f) > 1 else None)
    if call:
        rec["state"] = "finished"
        for k in ("host", "start_utc", "end_utc", "worktree_head", "rc", "audit_rc"):
            rec[k] = call.get(k)
    if audit:
        rec["audit_status"], rec["classification_matches"] = audit.get("status"), audit.get("classification_matches")
    if b0:
        cl = b0.get("classification") or {}
        rec["status"], rec["case_label"] = b0.get("status"), cl.get("case_label")
        for full, t in (cl.get("targets") or {}).items():
            short = TARGETS.get(full.split(".")[-1])
            if short:
                rec["targets"][short] = {"label": t.get("label"),
                                         "elapsed_s": t.get("determined_seconds_from_anchor"),
                                         "time_source": t.get("determined_time_source")}
    return rec


def cell(t):
    if not t:
        return "-"
    if t.get("elapsed_s") is not None:
        return f"{t['label']} {t['elapsed_s']:.0f}s"
    return t.get("label") or "?"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ssh-host", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    blobs = fetch(a.ssh_host)
    rows = [row(blobs, c, run) for c in CASES for run in ("first", "second")]
    if a.json:
        json.dump({"time_field": "b0.json classification.targets.<t>.determined_seconds_from_anchor", "rows": rows},
                  sys.stdout, indent=1)
        print()
        return
    print("elapsed = determined_seconds_from_anchor (b0_determined - run-start anchor); not engine-local time")
    print(f"{'case':5} {'run':6} {'state':22} {'RD':24} {'PC':24} {'host':6} {'start_utc':21} {'end_utc':21} "
          f"{'audit':11} {'match':5} head")
    for r in rows:
        host = (r["host"] or "-").split(".")[0]
        print(f"{r['case']:5} {r['run']:6} {r['state']:22} {cell(r['targets'].get('RD')):24} "
              f"{cell(r['targets'].get('PC')):24} {host:6} {r['start_utc'] or '-':21} {r['end_utc'] or '-':21} "
              f"{r['audit_status'] or '-':11} {str(r['classification_matches']):5} {(r['worktree_head'] or '-')[:8]}")


if __name__ == "__main__":
    main()
