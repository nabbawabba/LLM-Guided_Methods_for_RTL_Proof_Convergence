#!/usr/bin/env python3
"""fresh-sibling fs_cell.py v2 patch: the stock final on S replaces a refused conditional final only after a
positively known pre-launch conditional-certificate refusal (README.md). stdlib only.

  python3 -B apply.py --source <fresh-sibling/fs_cell.py> --out <isolated path>/fs_cell.py [--expect-base SHA256]

Writes ONLY --out (exclusive create; never the source). Refuses unless every replaced block occurs exactly once in the
source, the result compiles, and (when given) the source sha256 equals --expect-base. Prints the base and patched
sha256 and the block list as JSON. Four blocks: two module-level helpers after MAP; a duplicate-invocation guard at the
top of FSCell.branch_final; the call/response handling of FSCell.branch_final; the post-budget audit condition of
FSCell.finalize. No method is added to FSCell (the prospective-siblings composition check pins its method set).
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

A_OLD = r'''MAP = {"b2_final.py": "bgfs.py", "longc.py": "lcfs.py", "pair_final.py": "bgfs.py", "longh.py": "lcfs.py"}
'''
A_NEW = r'''MAP = {"b2_final.py": "bgfs.py", "longc.py": "lcfs.py", "pair_final.py": "bgfs.py", "longh.py": "lcfs.py"}

# v2 (combined-width/prospective-siblings/prelaunch-fallback): a refused conditional final is replaced by the stock
# final on S only when the server FinalSolve report itself proves the refusal happened before the prove limit was set
# and before any Jasper launch (launched exactly False, no native call, no limit, no prelaunch_validation_seconds,
# unchanged originals, clean unchanged source) AND at the conditional-certificate boundary. prem.py raises
# "conditional" (a conditional certificate does not re-derive), "premises" (premises.json does not re-derive) and
# "m2" (the retained cut query does not re-derive) only there. "exception" qualifies only when a conditional input
# that prem.py reads without its own refusal is positively observed absent. Everything else (transport, uncertain or
# post-launch refusal, existing output, setup or identity, no_room, malformed report) refuses cleanly. Fault-driven
# fallbacks carry a distinct label, so the prospective-siblings validator still reports them as technical faults.
PRELAUNCH_FALLBACK = {"conditional": "stock final on S",
                      "premises": "stock final on S (prelaunch revalidation fault)",
                      "m2": "stock final on S (prelaunch revalidation fault)"}
FAULT_FALLBACK = PRELAUNCH_FALLBACK["premises"]
CONFIRM_WHERE = "exception"


def prelaunch_refusal(rc, payload):
    """The refusal `where` of a conditional final proven to stop before its limit and launch, else None."""
    if rc != 2 or not isinstance(payload, dict) or payload.get("status") != "refused":
        return None
    refusal, timing = payload.get("refusal"), payload.get("timing")
    imm, src, after = payload.get("immutability"), payload.get("source"), payload.get("source_after")
    if (payload.get("launched") is not False or payload.get("native") is not None
            or payload.get("prove_limit_seconds") is not None
            or not isinstance(timing, dict) or "prelaunch_validation_seconds" in timing
            or not isinstance(refusal, dict) or not isinstance(imm, dict) or imm.get("unchanged") is not True
            or not isinstance(src, dict) or not isinstance(after, dict) or after.get("clean") is not True
            or not src.get("head") or after.get("head") != src.get("head")):
        return None
    where = refusal.get("where")
    return where if where in PRELAUNCH_FALLBACK or where == CONFIRM_WHERE else None


def conditional_inputs_absent(cell, name):
    """{path: present|absent} for the conditional inputs prem.py reads without its own refusal (premises.json, and for
    M2 its pointer files), from one clean shell answer; None when the answer is not clean (transport, rc, shape)."""
    q = rp.shlex.quote
    paths = [str(cell.r / "premises.json")]
    if name == "m2":
        paths += [str(cell.r / f"sib-m2-{cell.run_kind}-{c}.json") for c in cell.cond["m2"]]
    shell = "; ".join(f"if [ -e {q(p)} ]; then echo present; else echo absent; fi" for p in paths)
    try:
        proc = cell.ssh(f"cfinal-inputs-{name}", shell, timeout=60, check=False)[0]
    except lc.CellStop:
        return None
    lines = proc.stdout.decode(errors="replace").split()
    if proc.returncode != 0 or len(lines) != len(paths) or not set(lines) <= {"present", "absent"}:
        return None
    return dict(zip(paths, lines))
'''

B_OLD = r'''        b = self.record["branches"][name]
        fin = b["cfinal"] = {"status": None, "launched": False, "expected": list(chosen), "candidates": list(self.cond[name]),
'''
B_NEW = r'''        b = self.record["branches"][name]
        if "cfinal" in b:                                        # v2: one conditional final per branch, never re-sent
            b["cfinal"].setdefault("duplicate_invocations", []).append(self.now())
            self.save()
            return
        fin = b["cfinal"] = {"status": None, "launched": False, "expected": list(chosen), "candidates": list(self.cond[name]),
'''

C_OLD = r'''        try:
            rc, payload, started, end = self.tool_call(f"cfinal-{name}", args, self.a.native_ssh_timeout, tool="prem.py")
        except lc.CellStop as stop:
            fin.update(status=stop.outcome)
            return
        payload = payload or {}
        fin.update(rc=rc, server_status=payload.get("status"), refusal=payload.get("refusal"),
                   prove_limit_seconds=payload.get("prove_limit_seconds"), dispatch_t=started - self.t0,
                   end_t=end - self.t0, within_budget=end <= self.deadline, native=payload.get("native"),
                   conditional=payload.get("conditional"), roster=(payload.get("original") or {}).get("certificates"))
        if payload.get("status") != "completed" or rc != 0:
            fin["status"] = "refused"
            if (payload.get("refusal") or {}).get("where") == "conditional":   # nothing launched: stock final on S
                fin["fallback"] = "stock final on S"
                return super().branch_final(name, chosen, [])
            return
        fin.update(status="completed", launched=True)
'''
C_NEW = r'''        fin["launched"] = None                                   # v2: unknown until the server answers
        self.save()
        try:
            rc, payload, started, end = self.tool_call(f"cfinal-{name}", args, self.a.native_ssh_timeout, tool="prem.py")
        except lc.CellStop as stop:
            fin.update(status=stop.outcome)                      # v2: launch uncertain; never a fallback
            return
        raw, payload = payload, (payload if isinstance(payload, dict) else {})
        launched = payload.get("launched")
        fin.update(rc=rc, server_status=payload.get("status"), refusal=payload.get("refusal"),
                   server_launched=launched, launched=launched if isinstance(launched, bool) else None,
                   prove_limit_seconds=payload.get("prove_limit_seconds"), dispatch_t=started - self.t0,
                   end_t=end - self.t0, within_budget=end <= self.deadline, native=payload.get("native"),
                   conditional=payload.get("conditional"), roster=(payload.get("original") or {}).get("certificates"))
        if payload.get("status") != "completed" or rc != 0:
            if payload.get("status") == "no_room" and launched is False:
                fin.update(status="insufficient_time", reason="server: no room after validation")
                return
            fin["status"] = "refused"
            where = prelaunch_refusal(rc, raw)
            label = PRELAUNCH_FALLBACK.get(where)
            if where == CONFIRM_WHERE:
                seen = None if fb.final_estimate(self.remaining()) is None else conditional_inputs_absent(self, name)
                fin["conditional_inputs"] = seen
                label = FAULT_FALLBACK if seen and "absent" in seen.values() else None
            fin.update(prelaunch_where=where, fallback=label)
            if label is None or b["final"] != {"status": "replaced_by_conditional_final", "launched": False}:
                fin["fallback"] = None
                self.save()
                return
            self.save()
            return super().branch_final(name, chosen, [])        # once, on S only; the stock tool revalidates S
        fin.update(status="completed", launched=True)
'''

D_OLD = r'''            if fin.get("launched"):
'''
D_NEW = r'''            if fin.get("launched") is not False and fin.get("args"):     # v2: an uncertain launch is audited too
'''

BLOCKS = (("helpers", A_OLD, A_NEW), ("duplicate_guard", B_OLD, B_NEW), ("response", C_OLD, C_NEW),
          ("finalize_audit", D_OLD, D_NEW))


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def patch_text(text):
    """The v2 text; ValueError unless every block's old text occurs exactly once (so a patched copy is refused)."""
    for name, old, new in BLOCKS:
        n = text.count(old)
        if n != 1:
            raise ValueError(f"block {name}: expected exactly one occurrence, found {n}")
        text = text.replace(old, new)
    compile(text, "fs_cell.py", "exec")
    return text


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--source", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--expect-base")
    a = p.parse_args(argv)
    base = a.source.read_bytes().decode()                  # bytes: no newline translation in the digest
    if a.expect_base and sha(base) != a.expect_base:
        raise SystemExit(f"source sha256 {sha(base)} != --expect-base {a.expect_base}")
    if a.out.resolve() == a.source.resolve():
        raise SystemExit("--out must not be the source (the patch never overwrites)")
    try:
        new = patch_text(base)
    except (ValueError, SyntaxError) as exc:
        raise SystemExit(f"refused: {exc}")
    with open(a.out, "xb") as f:
        f.write(new.encode())
    print(json.dumps({"base_sha256": sha(base), "patched_sha256": sha(new), "out": str(a.out),
                      "blocks": [b[0] for b in BLOCKS]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
