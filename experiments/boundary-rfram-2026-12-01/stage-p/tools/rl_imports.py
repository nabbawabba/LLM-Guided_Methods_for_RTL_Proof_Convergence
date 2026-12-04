#!/usr/bin/env python3
"""Stage P copy. ONE addition, for the real-time M2-con final (the global cell's final is still running, so its run has
no result.json yet): the spec may name, instead of `shared_final_run_id`, `shared_final_dir` = <global server cell>/
final-shared | final-bh | cfinal-bh, written by the stock FinalSolve before it launches: request.json (the server's own
certificate list, re-derived and verified there) and base-script.tcl (the exact p_script whose assume lines the final
script carries; only the prove limit is swapped at launch). The assume roster is then read from base-script.tcl, and
the spec's certificates must equal the direct_global entries of request.json (same order, names, ids, expressions).
Entries of other kinds (a fork's conditional H, BH-branch evidence) are listed under `not_imported`, never imported.
With `shared_final_run_id` the behaviour is the Stage L/M one, byte for byte in its checks. The post-run audit
(rp_con.py audit) re-verifies with `shared_final_run_id` against the real final run.

Stage L: verify the certified global helpers of a finished global cell against their own proof records (zero
Jasper, read only). Run on the server (pure file reads of <WS>/artifacts/runs/*).

Input (built by the launcher from the global cell's cell.json `branches.shared.final`): a JSON object
  {"global_cell": <path>, "shared_final_run_id": <id>, "offset_seconds": F,
   "certificates": [{"assume": "civ_gh_cert_k", "candidate_id": ..., "direct_run_id": ..., "expression": ...,
                     "helper_key": ..., "kind": "direct_global"}, ...]}
For each certificate, refused unless:
  * kind is direct_global and the direct proof run exists, completed, clean (no tool_error), its script bytes hash to
    the manifest's script_sha256, has no stopat line, and holds exactly one `assert -name X {<expression>}` with the
    certificate's expression byte for byte;
  * that run's native record for X is an ordinary initialized global-helper proof (status = validity = raw = proven,
    query_kind global_helper, sst 0, helper 0, target_bound 0) and its assume roster is exactly the 5 original E;
  * the shared final of the global cell (shared_final_run_id) assumed it verbatim as `assume -name <civ_gh_cert_k>`.
Output: {"imported": [{"assume": "civ_ih_<k>", "expression", "proof": {...}}], "refused": [...], "offset_seconds": F}.
Scope (no rf_ram-private name) is checked again by native.check_imported inside the cut final.

  python3 -B rl_imports.py --ws WS --input imports-in.json            # prints the verified list
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

E5 = ["<embedded>::testbench._assume_0", "<embedded>::testbench.wrapper._assume_0",
      "<embedded>::testbench.wrapper._assume_0_1", "<embedded>::testbench.wrapper._assume_0_2",
      "<embedded>::testbench.wrapper._assume_0_3"]
ASSERT = re.compile(r"^\s*assert\s+-name\s+(\S+)\s+\{(.*)\}\s*$")
ASSUME = re.compile(r"^\s*assume\s+-name\s+(\S+)\s+\{(.*)\}\s*$")
CERT = re.compile(r"civ_gh_cert_(\d+)")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(ws, run_id):
    d = Path(ws) / "artifacts" / "runs" / run_id
    manifest = json.loads((d / "manifest.json").read_text())
    result = json.loads((d / "result.json").read_text())
    script = Path(manifest["script"])
    data = script.read_bytes()
    return d, manifest, result, data


def verify(ws, cert, shared_assumes):
    """(imported record, None) or (None, reason)."""
    name, expr = cert.get("assume"), cert.get("expression")
    m = CERT.fullmatch(str(name))
    if not m or not isinstance(expr, str) or cert.get("kind") != "direct_global" or not cert.get("direct_run_id"):
        return None, f"{name}: not a direct_global certificate with an expression and a direct proof run"
    try:
        d, manifest, result, data = run(ws, cert["direct_run_id"])
    except (OSError, ValueError, KeyError) as exc:
        return None, f"{name}: direct proof run unreadable: {exc}"
    if sha(data) != manifest.get("script_sha256") or result.get("outcome") != "completed" or result.get("returncode") != 0:
        return None, f"{name}: direct proof run not completed or script hash differs"
    events = result.get("events") or []
    if any(e.get("event") in ("tool_error",) for e in events):
        return None, f"{name}: tool error in the direct proof run"
    text = data.decode()
    if re.search(r"^\s*stopat\s+(?!-list)", text, re.M):
        return None, f"{name}: the direct proof script has a stopat"
    asserts = [ASSERT.match(l).groups() for l in text.splitlines() if ASSERT.match(l)]
    mine = [a for a in asserts if a[1] == expr]
    if len(mine) != 1 or len(asserts) != 1:
        return None, f"{name}: the direct proof script does not assert exactly this expression once"
    prop = mine[0][0]
    rec = [e for e in events if e.get("event") == "property" and str(e.get("property")).split("::")[-1] == prop]
    ok = (len(rec) == 1 and rec[0].get("status") == rec[0].get("validity_status") == rec[0].get("raw_reason") == "proven"
          and rec[0].get("query_kind") == "global_helper"
          and (rec[0].get("sst"), rec[0].get("helper"), rec[0].get("target_bound")) == ("0", "0", "0"))
    if not ok:
        return None, f"{name}: the direct proof record of {prop} is not an ordinary proven global-helper record"
    rosters = [e for e in events if e.get("event") == "cti_rosters"]
    if len(rosters) != 1 or sorted(str(rosters[0].get("assumes", "")).split()) != sorted(E5):
        return None, f"{name}: the direct proof assumed more than the five original assumptions"
    if shared_assumes.get(name) != expr:
        return None, f"{name}: the shared final did not assume this text under this name"
    return {"assume": f"civ_ih_{m.group(1)}", "expression": expr,
            "proof": {"certificate_assume": name, "candidate_id": cert.get("candidate_id"),
                      "helper_key": cert.get("helper_key"), "direct_run_id": cert["direct_run_id"],
                      "direct_property": prop, "direct_script_sha256": manifest.get("script_sha256"),
                      "direct_engine_jobs": manifest.get("engine_jobs"), "engine": rec[0].get("engine"),
                      "engine_local_seconds": rec[0].get("time")}}, None


FINAL_DIRS = ("final-shared", "final-bh", "cfinal-bh")
KEYS = ("assume", "candidate_id", "direct_run_id", "expression", "helper_key", "kind")


def shared_source(ws, spec):
    """(script bytes, source label, not_imported, problems)."""
    if spec.get("shared_final_run_id"):
        _, _, _, data = run(ws, spec["shared_final_run_id"])
        return data, {"shared_final_run_id": spec["shared_final_run_id"]}, [], []
    d = Path(str(spec.get("shared_final_dir", "")))
    cell = Path(str(spec.get("global_server_cell", "")))
    if d.name not in FINAL_DIRS or d.parent.resolve() != cell.resolve() or not cell.is_relative_to(Path(ws)):
        return b"", {}, [], [f"shared_final_dir {d} is not <global server cell>/{'|'.join(FINAL_DIRS)}"]
    req = json.loads((d / "request.json").read_text())
    certs = req.get("certificates") or []
    direct = [c for c in certs if c.get("kind") == "direct_global"]
    problems = []
    if [{k: c.get(k) for k in KEYS} for c in direct] != [{k: c.get(k) for k in KEYS} for c in spec["certificates"]]:
        problems.append("the spec's certificates are not the direct_global entries of the final's request.json")
    data = (d / "base-script.tcl").read_bytes()
    label = {"shared_final_dir": str(d), "request_sha256": sha((d / "request.json").read_bytes()),
             "base_script_sha256": sha(data)}
    return data, label, [{k: c.get(k) for k in ("assume", "candidate_id", "kind")} for c in certs
                         if c.get("kind") != "direct_global"], problems


def verify_all(ws, spec):
    data, source, not_imported, refused = shared_source(ws, spec)
    shared = {n: e for n, e in (ASSUME.match(l).groups() for l in data.decode().splitlines() if ASSUME.match(l))
              if n.startswith("civ_gh_cert_")}
    for row in not_imported:
        shared.pop(row["assume"], None)
    imported = []
    for cert in spec["certificates"]:
        row, why = verify(ws, cert, shared)
        (imported.append(row) if row else refused.append(why))
    for row in imported:
        row["proof"].update(source)
    extra = sorted(set(shared) - {c.get("assume") for c in spec["certificates"]})
    if extra:
        refused.append(f"the shared final assumed certificates not listed by the cell: {extra}")
    return {"global_cell": spec.get("global_cell"), "offset_seconds": spec.get("offset_seconds"),
            "shared_final_run_id": spec.get("shared_final_run_id"), "source": source, "not_imported": not_imported,
            "imported": imported, "refused": refused}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--ws", required=True)
    p.add_argument("--input", required=True)
    a = p.parse_args(argv)
    out = verify_all(a.ws, json.loads(Path(a.input).read_text()))
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0 if out["imported"] and not out["refused"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
