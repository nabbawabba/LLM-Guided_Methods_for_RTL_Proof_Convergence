#!/usr/bin/env python3
"""All-8 rerun stage 2: BH-S inputs and session list (client side; zero Jasper, zero model). Nothing happens at import.

A copy of Stage AW's bhs_prep.py (sha256 in pins.json; never imported or edited). Changes, of location only: inputs
from stage-2/pools (s2_gather.py), outputs stage-2/bhs/inputs, draws 21-26, staged to
artifacts/all8-rerun-20261207/stage-2/bhs/tools together with s2_bhs_server.py, s2_bhscall.sh, s2_runner.py and the
byte copy of t4watch.py; plus the `rehearsal` verb (rehearsal-helpers.json and one X-... entry in sessions.json; the
registered run list is never changed by it). The Stage AW docstring follows.

  python3 -B s2_bhs_prep.py prep --draws 21 [22 ...] [--ssh-host eda-3] [--dry]
  python3 -B s2_bhs_prep.py rehearsal --helpers FILE --id X-... --draw D --T 450|600 --case C [--cap S] [--ssh-host H]
  python3 -B s2_bhs_prep.py stage [--ssh-host eda-3]       # (re)stage the tools and inputs only

Stage AW BH-S inputs and session list (Job 9; client side; zero Jasper, zero model). Nothing happens at import.

  python3 -B stage-aw/bhs/tools/bhs_prep.py prep --draws 16 [17] [--ssh-host eda-3] [--dry]

Reads the Stage AW gather output (stage-aw/pools/d<d>-{helpers,p2list,pools,pools-T450}.json, written by
aw_gather.py gather) and writes stage-aw/bhs/inputs/{helpers.json, own.json, sessions.json} in Stage AV's formats:
  helpers.json  {"cells": {...}, "helpers": [...]}  the gathered certified helpers (AR format, unchanged)
  own.json      {d: {case: {rd, pc, how}}}           BH-alone times of the phase-1 cells (the gathered bh_alone)
  sessions.json run list: per draw d and T in (450, 600), every instruction with RD or PC not determined by its own
                BH run at case clock <= T; run ids S-d<d>-T<T>-<case>; order BGE first, then draw, T (600 first), case.
Checks before writing: the pool rule of av_server.pool() applied here equals the gathered pools d<d>-T600 and d<d>-T450
entry for entry; a draw already in inputs/helpers.json must be unchanged; a run listed before stays listed. Then
stages bhs_server.py, bhscall.sh, helpers.json and sessions.json to $BHS/tools (sha256 checked both ends).
"""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent       # all8-rerun-2026-12-07/stage-2/tools
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import s2_paths as SP                        # noqa: E402
STAGE = SP.STAGE                             # all8-rerun-2026-12-07/stage-2
BSTAGE = STAGE / "bhs"
L = SP.OLD
INP = BSTAGE / "inputs"
POOLS = STAGE / "pools"
BHS = SP.guard(SP.SERVER_BHS + "/x")[:-2]
CASES9 = ["add", "xori", "srai", "jalr", "sw", "bge", "andi", "sb", "slt"]
TS = (450, 600)
STAGED = ("s2_bhs_server.py", "s2_bhscall.sh", "s2_runner.py", "t4watch.py")
ENV = dict(os.environ, PATH=str(L / "stage-z" / "bin") + ":" + os.environ.get("PATH", ""))
sys.dont_write_bytecode = True


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pool(helpers, d, T):
    """av_server.pool(), the same rule (t_cert <= T, case order then n, exact duplicate expressions dropped)."""
    hs = [h for h in helpers if h["draw"] == d and h["t_cert"] <= T]
    hs.sort(key=lambda h: (CASES9.index(h["case"]), h["n"]))
    seen, out, dup = {}, [], []
    for h in hs:
        if h["expression"] in seen:
            dup.append({"helper": "%s/%s" % (h["case"], h["candidate_id"]), "same_as": seen[h["expression"]]})
            continue
        seen[h["expression"]] = "%s/%s" % (h["case"], h["candidate_id"])
        out.append(h)
    return ["%s/%s@%.1f" % (h["case"], h["candidate_id"], h["t_cert"]) for h in out], dup


def listed(own, T):
    return [c for c in CASES9 if any(own[c][t] is None or own[c][t] > T for t in ("rd", "pc"))]


def sessions(own_all):
    run, per = [], {}
    for d in sorted(own_all, key=int):
        for T in TS:
            ls = listed(own_all[d], T)
            per["d%s-T%d" % (d, T)] = {"listed": ls}
            run += [{"id": "S-d%s-T%d-%s" % (d, T, c), "draw": int(d), "T": T, "case": c} for c in ls]
    run.sort(key=lambda x: (x["case"] != "bge", x["draw"], -x["T"], CASES9.index(x["case"])))
    return {"run": run, "reuse": [], "rehearsals": [], "per_draw_T": per,
            "rule": "listed = RD or PC not determined by the instruction's own BH run at case clock <= T"}


def draw_inputs(d):
    files = {k: POOLS / ("d%d-%s.json" % (d, k)) for k in ("helpers", "p2list", "pools", "pools-T450")}
    miss = [str(f) for f in files.values() if not f.is_file()]
    if miss:
        raise SystemExit("prep refused: missing %s (run s2_gather.py gather --draw %d)" % (miss, d))
    hdoc = json.loads(files["helpers"].read_text())
    pools = dict(json.loads(files["pools"].read_text()), **json.loads(files["pools-T450"].read_text()))
    problems = []
    for T in TS:
        key = "d%d-T%d" % (d, T)
        mine, dup = pool(hdoc["helpers"], d, T)
        if pools.get(key, {}).get("pool") != mine or pools.get(key, {}).get("dropped") != dup:
            problems.append("%s: av_server's pool rule differs from the gathered pool" % key)
    bh = json.loads(files["p2list"].read_text())["bh_alone"]
    own = {c: {"rd": bh[c]["rd"], "pc": bh[c]["pc"], "how": bh[c]["how"]} for c in CASES9}
    return hdoc, own, problems


def stage_server(host):
    q = shlex.quote
    files = [HERE / n for n in STAGED] + [f for f in (INP / "helpers.json", INP / "sessions.json",
                                                      INP / "rehearsal-helpers.json") if f.is_file()]
    subprocess.run(["ssh", "-o", "BatchMode=yes", host, "mkdir -p %s/tools %s/runs %s/calls %s/logs" % ((BHS,) * 4)],
                   check=True, env=ENV)
    subprocess.run(["scp", "-q", "-o", "BatchMode=yes"] + [str(f) for f in files] + ["%s:%s/tools/" % (host, BHS)],
                   check=True, env=ENV)
    out = subprocess.run(["ssh", "-o", "BatchMode=yes", host, "cd %s/tools && sha256sum %s" % (
        q(BHS), " ".join(f.name for f in files))], capture_output=True, text=True, check=True, env=ENV).stdout
    got = {l.split()[1]: l.split()[0] for l in out.splitlines() if l.strip()}
    want = {f.name: sha(f) for f in files}
    return got == want, want


def build(draws):
    """(helpers doc, own, sessions doc, problems) for the draws already prepared plus `draws`."""
    old_h = json.loads((INP / "helpers.json").read_text()) if (INP / "helpers.json").is_file() else \
        {"cells": {}, "helpers": []}
    old_o = json.loads((INP / "own.json").read_text()) if (INP / "own.json").is_file() else {}
    old_s = json.loads((INP / "sessions.json").read_text()) if (INP / "sessions.json").is_file() else {}
    helpers = [h for h in old_h["helpers"] if h["draw"] not in draws]
    cells = {k: v for k, v in old_h["cells"].items() if int(k.split("/")[0]) not in draws}
    own_all = {k: v for k, v in old_o.items() if int(k) not in draws}
    problems = []
    for d in draws:
        if d not in SP.DRAWS:
            problems.append("draw %d: stage-2 BH-S covers the stage-1 draws %s" % (d, SP.DRAWS))
            continue
        hdoc, own, p = draw_inputs(d)
        problems += p
        prev = [h for h in old_h["helpers"] if h["draw"] == d]
        if prev and prev != hdoc["helpers"]:
            problems.append("draw %d: helpers differ from the ones already staged" % d)
        if str(d) in old_o and old_o[str(d)] != own:
            problems.append("draw %d: BH-alone times differ from the ones already staged" % d)
        helpers += hdoc["helpers"]
        cells.update(hdoc["cells"])
        own_all[str(d)] = own
    helpers.sort(key=lambda h: (h["draw"], CASES9.index(h["case"]), h["n"]))
    sdoc = sessions(own_all)
    sdoc["rehearsals"] = old_s.get("rehearsals") or []
    gone = [x["id"] for x in old_s.get("run") or [] if x["id"] not in {y["id"] for y in sdoc["run"]}]
    if gone:
        problems.append("runs listed before are no longer listed: %s" % gone)
    return {"cells": cells, "helpers": helpers}, own_all, sdoc, problems


def rehearsal(a, host):
    """Add one rehearsal X-... entry (its own helpers file; registered runs unchanged) and stage."""
    def opt(k):
        return a[a.index(k) + 1] if k in a[:-1] else None
    rid, src = opt("--id"), opt("--helpers")
    d, T, case, cap = opt("--draw"), opt("--T"), opt("--case"), opt("--cap")
    if not (rid and rid.startswith("X-") and src and d and T in ("450", "600") and case in CASES9):
        print("rehearsal needs --id X-..., --helpers FILE, --draw D, --T 450|600, --case C [--cap S]")
        return 2
    hdoc = json.loads(Path(src).read_text())
    if not any(h["draw"] == int(d) for h in hdoc["helpers"]):
        print("rehearsal refused: %s holds no helper of draw %s" % (src, d))
        return 2
    sdoc = json.loads((INP / "sessions.json").read_text()) if (INP / "sessions.json").is_file() else \
        {"run": [], "reuse": [], "rehearsals": [], "per_draw_T": {}, "rule": ""}
    if any(x["id"] == rid for x in sdoc["rehearsals"]):
        print("rehearsal refused: %s already listed" % rid)
        return 2
    old = INP / "rehearsal-helpers.json"
    if old.is_file() and json.loads(old.read_text()) != {"helpers": hdoc["helpers"], "source": str(src)}:
        print("rehearsal refused: inputs/rehearsal-helpers.json holds another source")
        return 2
    INP.mkdir(parents=True, exist_ok=True)
    old.write_text(json.dumps({"helpers": hdoc["helpers"], "source": str(src)}, indent=1, sort_keys=True) + "\n")
    sdoc["rehearsals"].append({"id": rid, "draw": int(d), "T": int(T), "case": case,
                               "cap_s": None if cap is None else int(cap), "source": str(src)})
    (INP / "sessions.json").write_text(json.dumps(sdoc, indent=1, sort_keys=True) + "\n")
    ok, shas = stage_server(host)
    print(json.dumps({"rehearsal": rid, "staged": ok, "sha256": {k: v[:16] for k, v in shas.items()}}, indent=1))
    return 0 if ok else 2


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    host = a[a.index("--ssh-host") + 1] if "--ssh-host" in a[:-1] else "eda-3"
    if a and a[0] == "rehearsal":
        return rehearsal(a, host)
    if a and a[0] == "stage":
        ok, shas = stage_server(host)
        print(json.dumps({"staged": ok, "sha256": {k: v[:16] for k, v in shas.items()}}, indent=1))
        return 0 if ok else 2
    if not a or a[0] != "prep" or "--draws" not in a:
        print(__doc__)
        return 2
    draws = []
    for x in a[a.index("--draws") + 1:]:
        if x.startswith("--"):
            break
        draws.append(int(x))
    host = a[a.index("--ssh-host") + 1] if "--ssh-host" in a[:-1] else "eda-3"
    hdoc, own_all, sdoc, problems = build(draws)
    if problems:
        print(json.dumps({"refused": problems}, indent=1))
        return 2
    summary = {"draws": sorted(own_all, key=int), "helpers": len(hdoc["helpers"]), "run": len(sdoc["run"]),
               "per_draw_T": {k: v["listed"] for k, v in sdoc["per_draw_T"].items()}}
    if "--dry" in a:
        summary["dry"] = "nothing written, nothing staged"
        print(json.dumps(summary, indent=1))
        return 0
    INP.mkdir(exist_ok=True)
    (INP / "helpers.json").write_text(json.dumps(hdoc, indent=1, sort_keys=True) + "\n")
    (INP / "own.json").write_text(json.dumps(own_all, indent=1, sort_keys=True) + "\n")
    (INP / "sessions.json").write_text(json.dumps(sdoc, indent=1, sort_keys=True) + "\n")
    ok, shas = stage_server(host)
    summary.update(staged=ok, sha256={k: v[:16] for k, v in shas.items()})
    print(json.dumps(summary, indent=1))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
