"""Stage AL Part 2 server-side tool (Python 3.9, no third-party imports). No model call, no Jasper call.

Transplant of bge-7's h_pc_aligned into the four failed BGE draws (stage-al/PROTOCOL.md, Part 2). Script base = the
Part 1 base (stored bge-7 round-3 retry script, sha 002452bd...): its six `assume -name civ_gh_cert_<k>` lines are
replaced by the helper assume lines of the draw, copied byte for byte from that draw's stored BH shared-final script
(final-shared/solve/script.tcl; it assumes every certificate the cell certified), plus, for transplants, bge-7's
h_pc_aligned line with only its assume name changed to civ_gh_x7_pc_aligned (expression byte-identical); the limit
60 s -> 300 s. All five draws load the same prepared load.tcl bytes (sha256 814bfc01...), so the base's load line is
kept. The zero-context diff must show exactly: the six base helper lines and the limit line removed; the new helper
lines and the 300 s limit line added.

  python3 -I al2_server.py plan | build | check | collect
"""
import difflib, json, re, sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import al_server as p1  # noqa: E402  (Part 1 tool, unchanged: SRC, LIMIT, sha, shs, one)

A = p1.A
DRAWS = {"bge-6": A + "/stage-ag/global/bge-6/ag-g-bge-6", "bge-8": A + "/stage-aj/global/bge-8/ag-g-bge-8",
         "bge-9": A + "/stage-aj/global/bge-9/ag-g-bge-9", "bge-10": A + "/stage-aj/global/bge-10/ag-g-bge-10",
         "bge-7": A + "/stage-ag/global/bge-7/ag-g-bge-7"}
LOAD_SHA = "814bfc012e61c0c5"
X7 = "civ_gh_x7_pc_aligned"
RUNS = {"B1": ("bge-6", True), "B2": ("bge-8", True), "B3": ("bge-9", True), "B4": ("bge-10", True),
        "B5": ("pair", None),
        "B6": ("bge-6", False), "B7": ("bge-8", False), "B8": ("bge-9", False), "B9": ("bge-10", False)}
ORDER = ["B1", "B6", "B2", "B7", "B3", "B8", "B4", "B9", "B5"]
EXPECT_N = {"bge-6": 4, "bge-8": 5, "bge-9": 7, "bge-10": 4}


def helper_lines(draw):
    s = DRAWS[draw] + "/final-shared/solve/script.tcl"
    lines = [l for l in Path(s).read_text().splitlines(True) if l.startswith("assume -name civ_gh_cert_")]
    req = json.load(open(DRAWS[draw] + "/final-shared/request.json"))
    ids = [c.get("candidate_id") or (c.get("binding") or {}).get("candidate_id") for c in req.get("certificates") or []]
    if p1.sha(DRAWS[draw] + "/job/prepared/load.tcl")[:16] != LOAD_SHA:
        raise SystemExit("%s load.tcl differs" % draw)
    return lines, s, p1.sha(s), ids


def bge7(k):
    lines, _, _, ids = helper_lines("bge-7")
    return lines[k - 1], ids[k - 1]


def derive(rid):
    draw, transplant = RUNS[rid]
    base = Path(p1.SRC).read_text().splitlines(True)
    if p1.sha(p1.SRC) != p1.SRC_SHA:
        raise SystemExit("base script sha256 differs")
    gh = [i for i, l in enumerate(base) if l.startswith("assume -name civ_gh_cert_")]
    if len(gh) != 6 or gh != list(range(gh[0], gh[0] + 6)):
        raise SystemExit("base helper block not found")
    pa, pa_id = bge7(5)
    if pa_id != "h_pc_aligned" or "(wrapper.uut.cpu.gen_debug.debug.pc & 3) == 0" not in pa:
        raise SystemExit("bge-7 cert_5 is not h_pc_aligned")
    if draw == "pair":
        cf, cf_id = bge7(2)
        if cf_id != "h_counter_fetch_idle":
            raise SystemExit("bge-7 cert_2 is not h_counter_fetch_idle")
        add, src, src_sha, ids = [cf, pa], DRAWS["bge-7"] + "/final-shared/solve/script.tcl", None, [cf_id, pa_id]
        src_sha = p1.sha(src)
    else:
        add, src, src_sha, ids = helper_lines(draw)
        if len(add) != EXPECT_N[draw] or len(ids) != len(add):
            raise SystemExit("%s: %d helper lines, %d ids, expected %d" % (draw, len(add), len(ids), EXPECT_N[draw]))
        add, ids = list(add), list(ids)
        if transplant:
            add.append(pa.replace("assume -name civ_gh_cert_5 ", "assume -name %s " % X7, 1))
            ids.append("h_pc_aligned (bge-7, transplanted)")
    names = [re.match(r"^assume -name (\S+) ", l).group(1) for l in add]
    if len(set(names)) != len(names):
        raise SystemExit("%s: assume name clash" % rid)
    lim = base.index("set_prove_time_limit 60s\n")
    new_lines = base[:gh[0]] + add + base[gh[-1] + 1:]
    new_lines = [("set_prove_time_limit %ds\n" % p1.LIMIT if l == "set_prove_time_limit 60s\n" else l) for l in new_lines]
    new = "".join(new_lines)
    diff = list(difflib.unified_diff(base, new_lines, p1.SRC, "stage-al/runs/%s/script.tcl" % rid, n=0))
    minus = [l[1:] for l in diff if l.startswith("-") and not l.startswith("---")]
    plus = [l[1:] for l in diff if l.startswith("+") and not l.startswith("+++")]
    old, new_h = Counter(base[i] for i in gh), Counter(add)
    want_minus = list((old - new_h).elements()) + [base[lim]]
    want_plus = list((new_h - old).elements()) + ["set_prove_time_limit %ds\n" % p1.LIMIT]
    if sorted(minus) != sorted(want_minus) or sorted(plus) != sorted(want_plus):
        raise SystemExit("%s: diff is not exactly the replaced helper block and the limit line" % rid)
    if re.search(r"^\s*stopat ", new, re.M) or len(re.findall(r"^set civ_reason \[prove ", new, re.M)) != 1:
        raise SystemExit("%s: stopat or prove call not as stored" % rid)
    plan = {"schema": "stage-al-run-2", "id": rid, "tag": "al-p2-%s" % rid, "draw": draw, "transplant": transplant,
            "kept_names": names, "kept_helpers": ids, "left_out": [], "helper_source_script": src,
            "helper_source_sha256": src_sha, "reference_script": p1.SRC, "reference_sha256": p1.SRC_SHA,
            "limit_s": p1.LIMIT, "watchdog_s": p1.WATCHDOG, "engine_jobs": p1.JOBS, "civ_tcl_sha256": p1.CIV_TCL_SHA,
            "worktree": p1.FP + "/worktrees/rfram-stageag-bd91ea3", "worktree_head": p1.HEAD,
            "diff_check": "pass", "script_sha256": p1.shs(new), "tool_sha256": p1.sha(__file__)}
    return plan, new, "".join(diff)


def build(write):
    rows = []
    for rid in ORDER:
        plan, text, diff = derive(rid)
        if write:
            d = Path(p1.AL, "runs", rid)
            d.mkdir(parents=True, exist_ok=False)
            (d / "script.tcl").write_text(text)
            (d / "script.diff").write_text(diff)
            plan["script"] = str(d / "script.tcl")
            (d / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
        rows.append({"id": rid, "draw": plan["draw"], "names": plan["kept_names"], "helpers": plan["kept_helpers"],
                     "source": plan["helper_source_script"].replace(A + "/", ""),
                     "script_sha256": plan["script_sha256"][:16]})
    print(json.dumps({"runs": rows, "written": write}, indent=1))


def check():
    bad = []
    for rid in ORDER:
        plan, text, diff = derive(rid)
        d = Path(p1.AL, "runs", rid)
        if (d / "script.tcl").read_text() != text or (d / "script.diff").read_text() != diff or \
                json.load(open(d / "plan.json"))["script_sha256"] != plan["script_sha256"]:
            bad.append(rid)
    print(json.dumps({"ok": not bad, "problems": bad}, indent=1))


def collect():
    out = []
    for rid in ORDER:
        r = p1.one(rid)
        plan = json.load(open(Path(p1.AL, "runs", rid, "plan.json")))
        r["draw"], r["transplant"] = plan["draw"], plan["transplant"]
        out.append(r)
    print(json.dumps({"stage": "AL part 2", "base": p1.SRC, "calls": out}, indent=1, sort_keys=True))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"plan": lambda: build(False), "build": lambda: build(True), "check": check, "collect": collect}.get(
        cmd, lambda: sys.exit(__doc__))()
