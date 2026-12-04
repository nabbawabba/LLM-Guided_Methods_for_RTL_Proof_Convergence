"""Stage AD server-side tool (Python 3.9, no third-party imports). No model call, no Jasper call.

Stage AD: the stored, certified global helper sets that Stage AA replayed (the M2-con cut finals of the main
matrix), run in a final on the SECOND boundary cut `wrapper.uut.rf_ram_if` (8 outputs free) with a reused seed
contract set (BGE-case set; ADD-case set for case BGE) instead of the `rf_ram` contract.

Usage (on an EDA host, `python3 -I ad_server.py <cmd> ...`):
  plan    [--ids a,b] [--allow-internal]   derive every script in memory, run all checks, print; writes nothing.
  build   [--ids a,b] [--allow-internal]   as plan, then write $AD/sets/<id>/{script.tcl,script.diff,plan.json}
                                           (refuses an existing set dir) and $AD/inventory.json (refuses if present
                                           unless --ids given, then it is merged per id with a rebuild check).
  check                                    re-derive every built set and require byte-identical script/diff/plan
                                           fields and unchanged reference/seed/helper sha256 values.
  (every command takes --group primary|internal; default primary; the groups have separate set dirs,
   inventories and call-tag prefixes: sets/ inventory.json ad-<id>-a<k>, sets-internal/
   inventory-internal.json adi-<id>-a<k>)
  collect                                  read $AD/calls/<tag>.* and print one JSON document (status, seconds from
                                           prove_start to the determination stamp, validity with reasons).

Derivation of a set's script (reference = the stored M2-con cut final script of that draw, as in Stage AA's
inventory; read only):
  1. the three cut-definition lines (`set civ_inst`, `set civ_ports`, `set civ_outputs`) and the trace-export
     `set civ_interface` line are replaced by the `rf_ram_if` versions, taken byte for byte from the stored
     seeded `rf_ram_if` finals (stage-x/finals/*-rcasfs-<src>-*); all those finals must agree on the four lines;
  2. the contract block (`assume -name civ_hc_*` + its `h_contract` emit line, one pair per contract) is replaced
     by the seed block: one pair per seed contract, in the seed file's order, expression taken from the seed JSON
     (sha256 of the file checked against the registered value; each expression's text_sha256 checked) and port
     names qualified with `wrapper.uut.rf_ram_if.`; every rendered line must equal, byte for byte, the line of
     the same name in every stored seeded final that contains it, and at least one stored final must contain all;
  3. nothing else changes: the helper pairs (`assume -name civ_ih_*` + `h_imported_helper` emit), the load line,
     the prove limit, stamps, trace export and report stay as stored. A unified diff (zero context) must remove
     exactly the old lines of 1-2 and add exactly the new ones; otherwise the set is refused.
  Exclusion: a helper line naming a signal inside `wrapper.uut.rf_ram_if.` or `wrapper.uut.rf_ram.` (inside the
  cut instance) excludes the set, unless --allow-internal (then plan.json records it). Helper text is never edited.
  Cross-check (recorded, informational): with the helper pairs removed, the derived script must equal the stored
  seeded BC final of the same case and seed source except the load line and the limit line.
"""
import difflib, glob, hashlib, json, os, re, sys
from pathlib import Path

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = FP + "/artifacts/boundary-rfram-20261201"
AD = A + "/stage-ad"
AA_INV = A + "/stage-aa/inventory.json"
AA_INV_SHA = "84636faa2f493b2e4a3f690bf176e00fc88613d5354ded8c33ae3686c22814b4"
T2RUN = A + "/stage-aa/tools/t2run.sh"
T2RUN_SHA = "ee8b22c251535eddb52c9f68ff37f5665eee5b7c9ddd02896018a961ee4acc56"
SEEDS = {"bge": (A + "/stage-x/seeds/rx-bc-bge-rcasf-n10-1.json",
                 "ac1a8eaa1056359f90658e5f095ca8ecaac7b80928325bf2fc2764f679bb3d63"),
         "add": (A + "/stage-x/seeds/rx-bc-add-rcasf-n10-1.json",
                 "b36b2a2f51d20cd7f576e8e7eded1cb50e432c279d5c16a0f4a4bb672b65d72b")}
INST = "wrapper.uut.rf_ram_if"
OUTPUTS = ["o_ready", "o_rdata0", "o_rdata1", "o_waddr", "o_wdata", "o_wen", "o_raddr", "o_ren"]
INTERNAL = re.compile(r"wrapper\.uut\.rf_ram(_if)?\.")
CUT_KEYS = ("set civ_inst ", "set civ_ports ", "set civ_outputs ", "set civ_interface ")
ENV_ASSUMES = 5
# Groups (never pooled). primary: helpers do not name rf_ram_if internals (registered Stage AD).
# internal: the 13 sets whose helpers name rf_ram_if internals (rgnt, rreq_r); built with --allow-internal, own
# set dir, inventory and call-tag prefix so that they cannot be confused with the primary group.
GROUPS = {"primary": {"sets": "sets", "inv": "inventory.json", "prefix": "ad", "marker": None},
          "internal": {"sets": "sets-internal", "inv": "inventory-internal.json", "prefix": "adi",
                       "marker": "internal-naming (helpers name rf_ram_if internals; not a pure rf_ram_if cut)"}}

sys.path.insert(0, A + "/stage-aa/tools")
import aa_server  # noqa: E402  (read-only helpers: sha, cut_times, jl, last_json)


def shs(s):
    return hashlib.sha256(s.encode()).hexdigest()


def src_for(case):
    return "add" if case == "bge" else "bge"


def cut_lines(text):
    out = {}
    for line in text.splitlines(True):
        for k in CUT_KEYS:
            if line.startswith(k):
                if k in out:
                    raise ValueError("duplicate %r" % k)
                out[k] = line
    if len(out) != 4:
        raise ValueError("cut lines missing: %s" % sorted(set(CUT_KEYS) - set(out)))
    return out


def pairs(text, kind):
    """Consecutive (assume, emit) pairs; kind hc|ih. Returns list of (name, assume_line, emit_line, index)."""
    lines = text.splitlines(True)
    pre, ev = {"hc": ("civ_hc_", "h_contract"), "ih": ("civ_ih_", "h_imported_helper")}[kind]
    out = []
    for i, line in enumerate(lines):
        m = re.match(r"^assume -name (%s\S+) \{.*\}\n$" % pre, line)
        if m:
            emit = "civ::emit [dict create event %s name %s]\n" % (ev, m.group(1))
            if i + 1 >= len(lines) or lines[i + 1] != emit:
                raise ValueError("assume %s not followed by its emit line" % m.group(1))
            out.append((m.group(1), line, emit, i))
    return out


def seed_template(src):
    """Cut lines and rendered seed lines as stored in the seeded rf_ram_if finals of this seed source."""
    finals = sorted(glob.glob(A + "/stage-x/finals/rx-*-*-rcasfs-%s-*/cut/script.tcl" % src))
    if not finals:
        raise ValueError("no stored seeded final for source %s" % src)
    cuts, lines_by_name, per_final = None, {}, []
    for f in finals:
        t = Path(f).read_text()
        c = cut_lines(t)
        if cuts is None:
            cuts = c
        elif c != cuts:
            raise ValueError("seeded finals disagree on cut lines: %s" % f)
        names = []
        for name, al, el, _ in pairs(t, "hc"):
            if not name.startswith("civ_hc_seed_"):
                continue
            names.append(name)
            if lines_by_name.setdefault(name, (al, el)) != (al, el):
                raise ValueError("seeded finals disagree on %s" % name)
        per_final.append({"script": f, "sha256": aa_server.sha(f), "seed_names": names})
    return cuts, lines_by_name, per_final


def render_seeds(src):
    path, want = SEEDS[src]
    got = aa_server.sha(path)
    if got != want:
        raise ValueError("seed file sha256 %s != registered %s" % (got, want))
    doc = json.load(open(path))
    cuts, stored, per_final = seed_template(src)
    ports = re.match(r"^set civ_ports \{(.*)\}\n$", cuts["set civ_ports "]).group(1).split()
    if re.match(r"^set civ_inst \{(.*)\}\n$", cuts["set civ_inst "]).group(1) != INST:
        raise ValueError("template instance is not %s" % INST)
    if re.match(r"^set civ_outputs \{(.*)\}\n$", cuts["set civ_outputs "]).group(1).split() != OUTPUTS:
        raise ValueError("template outputs differ from the 8 rf_ram_if outputs")
    pat = re.compile(r"(?<![\w$.'])(%s)(?!\w)" % "|".join(sorted(ports, key=len, reverse=True)))
    block, names, recs = [], [], []
    for c in doc["contracts"]:
        if shs(c["expression"]) != c["text_sha256"]:
            raise ValueError("text_sha256 mismatch for %s" % c["name"])
        name = "civ_hc_" + c["name"]
        q = pat.sub(lambda m: INST + "." + m.group(1), c["expression"])
        al = "assume -name %s {%s}\n" % (name, q)
        el = "civ::emit [dict create event h_contract name %s]\n" % name
        if name not in stored:
            raise ValueError("seed %s not present in any stored seeded final" % name)
        if stored[name] != (al, el):
            raise ValueError("rendered %s differs from the stored seeded final line" % name)
        block += [al, el]
        names.append(name)
        recs.append({"name": name, "source_id": c.get("source_id"), "source_round": c.get("source_round"),
                     "text_sha256": c["text_sha256"]})
    extra = set(stored) - set(names)
    if extra:
        raise ValueError("stored seeded finals hold seed names not in the seed file: %s" % sorted(extra))
    if not any(sorted(p["seed_names"]) == sorted(names) for p in per_final):
        raise ValueError("no stored seeded final contains all %d seeds" % len(names))
    return {"seed_file": path, "seed_file_sha256": got, "seed_source_cell": doc.get("source_cell"),
            "names": names, "contracts": recs, "block": block, "block_sha256": shs("".join(block)),
            "cuts": cuts, "template_finals": per_final}


def load_aa():
    got = aa_server.sha(AA_INV)
    if got != AA_INV_SHA:
        raise SystemExit("Stage AA inventory sha256 %s != %s" % (got, AA_INV_SHA))
    return json.load(open(AA_INV))


def derive(row, seed, allow_internal, setdir="sets"):
    """Returns (plan dict, new text, diff text) or raises ValueError with the refusal reason."""
    cd = row["case_draw"]
    case = cd.rsplit("-", 1)[0]
    cut = row["cut"]
    ref = cut["script"]
    if aa_server.sha(ref) != cut["script_sha256"]:
        raise ValueError("reference script sha256 differs from Stage AA inventory")
    old = Path(ref).read_text()
    if aa_server.sha(cut["load_tcl"]) != cut["load_tcl_sha256"]:
        raise ValueError("load.tcl sha256 differs from Stage AA inventory")
    helpers = pairs(old, "ih")
    contracts = pairs(old, "hc")
    if not helpers:
        raise ValueError("no imported helper in the reference")
    internal = [n for n, al, _, _ in helpers if INTERNAL.search(al)]
    sig = sorted(set(m.group(0) for _, al, _, _ in helpers for m in
                     re.finditer(r"wrapper\.uut\.rf_ram(?:_if)?\.[A-Za-z0-9_.]+", al)))
    if internal and not allow_internal:
        raise ValueError("EXCLUDED: helper(s) %s name signals inside the cut instance (%s)"
                         % (",".join(internal), ", ".join(sig)))
    # imported-helper record of the stored final: each line must equal its record (assume name + expression)
    res = json.load(open(str(Path(ref).parent.parent / "result.json")))
    imp = res["imports"]["verified"]["imported"]
    rec_lines = ["assume -name %s {%s}\n" % (i["assume"], i["expression"]) for i in imp]
    if rec_lines != [al for _, al, _, _ in helpers]:
        raise ValueError("helper lines differ from the stored final's imported-helper record")
    offset = res["imports"]["offset_seconds"]
    lines = old.splitlines(True)
    oc = cut_lines(old)
    # the contract block (possibly empty: the SB draws had no rf_ram contract) starts right after
    # `civ_h_facts after`, as consecutive pairs; the seed block goes in that place (as in the seeded finals)
    anchor = [i for i, l in enumerate(lines) if l == "civ_h_facts after\n"]
    if len(anchor) != 1:
        raise ValueError("no unique `civ_h_facts after` line")
    lo = anchor[0] + 1
    idx = [i for _, _, _, i in contracts]
    if idx != list(range(lo, lo + 2 * len(idx), 2)):
        raise ValueError("contract block not consecutive after `civ_h_facts after`")
    hi = lo + 2 * len(idx)
    new_lines = []
    for i, line in enumerate(lines):
        if i == lo:
            new_lines += seed["block"]
        if lo <= i < hi:
            continue
        k = next((k for k in CUT_KEYS if line.startswith(k)), None)
        new_lines.append(seed["cuts"][k] if k else line)
    new = "".join(new_lines)
    diff = list(difflib.unified_diff(lines, new_lines, ref, "stage-ad/%s/%s/script.tcl" % (setdir, cd), n=0))
    minus = [l[1:] for l in diff if l.startswith("-") and not l.startswith("---")]
    plus = [l[1:] for l in diff if l.startswith("+") and not l.startswith("+++")]
    want_minus = [l for i, l in enumerate(lines) if (lo <= i < hi) or any(l.startswith(k) for k in CUT_KEYS)]
    want_plus = []
    for i, l in enumerate(lines):
        if i == lo:
            want_plus += seed["block"]
        if any(l.startswith(k) for k in CUT_KEYS):
            want_plus.append(seed["cuts"][next(k for k in CUT_KEYS if l.startswith(k))])
    if minus != want_minus or plus != want_plus:
        raise ValueError("diff touches more than the cut lines and the contract block")
    lim = re.findall(r"^set_prove_time_limit (\d+)s$", new, re.M)
    if lim != [str(cut["limit"])] or len(re.findall(r"^set civ_reason \[prove ", new, re.M)) != 1:
        raise ValueError("limit or prove call not as stored")
    if re.search(r"^assume -name civ_hc_(?!seed_)", new, re.M) or "wrapper.uut.rf_ram.o_rdata" in new:
        raise ValueError("rf_ram contract or rf_ram cut left in the derived script")
    # informational cross-check against the stored seeded BC final of this case and source
    xc = {"compared_with": None, "result": "no stored seeded BC final for this case and source"}
    bc = sorted(glob.glob(A + "/stage-x/finals/rx-bc-%s-rcasfs-%s-*/cut/script.tcl" % (case, seed["src"])))
    if bc:
        ht = set(l for _, al, el, _ in helpers for l in (al, el))
        mine = [l for l in new_lines if l not in ht]
        theirs = Path(bc[0]).read_text().splitlines(True)
        d = [l for l in difflib.unified_diff(mine, theirs, n=0) if l[:1] in "+-" and l[:3] not in ("---", "+++")]
        other = [l for l in d if not l[1:].startswith(("source ", "set_prove_time_limit "))]
        xc = {"compared_with": bc[0], "compared_sha256": aa_server.sha(bc[0]),
              "result": "identical except load and limit lines" if not other else "OTHER DIFFERENCES",
              "other_lines": other[:6]}
    wd = int(round(float(cut["stored_watchdog_s"])))
    plan = {"schema": "stage-ad-set-1", "set_id": cd, "case": case, "seed_source": seed["src"],
            "reference_script": ref, "reference_sha256": cut["script_sha256"],
            "load_tcl": cut["load_tcl"], "load_tcl_sha256": cut["load_tcl_sha256"],
            "seed_file": seed["seed_file"], "seed_file_sha256": seed["seed_file_sha256"],
            "seed_source_cell": seed["seed_source_cell"], "seed_names": seed["names"],
            "seed_contracts": seed["contracts"], "seed_block_sha256": seed["block_sha256"],
            "seed_template_finals": [p["script"] for p in seed["template_finals"]],
            "cut_lines_sha256": shs("".join(seed["cuts"][k] for k in CUT_KEYS)),
            "helper_source_script": ref, "helper_names": [n for n, _, _, _ in helpers],
            "helper_lines_sha256": shs("".join(al + el for _, al, el, _ in helpers)),
            "helpers_match_import_record": True,
            "helpers_name_cut_instance_signals": internal, "cut_instance_signals_named": sig,
            "internal_helper_lines": [al.rstrip("\n") for n, al, _, _ in helpers if n in internal],
            "removed_contracts": [n for n, _, _, _ in contracts],
            "limit_s": cut["limit"], "watchdog_s": wd, "engine_jobs": 8,
            "m2c_final_dispatch_offset_s": offset,
            "stored_civ_tcl_sha256": cut["stored_civ_tcl_sha256"],
            "stage_aa_stored_cut_times": cut["stored_times"],
            "diff_removed": len(minus), "diff_added": len(plus), "diff_check": "pass",
            "seeded_bc_crosscheck": xc,
            "script_sha256": shs(new), "tool_sha256": aa_server.sha(__file__)}
    return plan, new, "".join(diff)


def run(ids, allow_internal, write, group="primary"):
    G = GROUPS[group]
    if group == "internal" and not allow_internal:
        raise SystemExit("group internal requires --allow-internal")
    inv = load_aa()
    rows = [r for r in inv["case_draws"] if not ids or r["case_draw"] in ids]
    rows.sort(key=lambda r: bool(r["pending_in_stored"]))   # Stage AA queue order: pending-in-stored sets last
    seeds = {}
    for s in ("bge", "add"):
        seeds[s] = render_seeds(s)
        seeds[s]["src"] = s
    sets, excl = [], []
    for r in rows:
        cd = r["case_draw"]
        try:
            plan, text, diff = derive(r, seeds[src_for(cd.rsplit("-", 1)[0])], allow_internal, G["sets"])
        except ValueError as e:
            excl.append({"set_id": cd, "reason": str(e)})
            continue
        if group == "internal":
            if not plan["helpers_name_cut_instance_signals"]:
                excl.append({"set_id": cd, "reason": "primary-group set (no helper names rf_ram_if internals)"})
                continue
            plan["group"] = G["marker"]
            plan["tag_prefix"] = G["prefix"]
        sets.append((plan, text, diff))
    for x in inv.get("exclusions", []):
        if not ids or x["case_draw"] in ids:
            excl.append({"set_id": x["case_draw"], "reason": "excluded in Stage AA: " + x["reason"]})
    out = []
    for plan, text, diff in sets:
        d = Path(AD, G["sets"], plan["set_id"])
        state = "derived"
        if write:
            d.mkdir(parents=True, exist_ok=False)
            (d / "script.tcl").write_text(text)
            (d / "script.diff").write_text(diff)
            plan["script"] = str(d / "script.tcl")
            (d / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
            state = "written"
        out.append({"set_id": plan["set_id"], "state": state, "limit_s": plan["limit_s"],
                     "helpers": len(plan["helper_names"]), "seeds": len(plan["seed_names"]),
                     "seed_source": plan["seed_source"], "diff": "-%d +%d %s" % (plan["diff_removed"],
                     plan["diff_added"], plan["diff_check"]), "crosscheck": plan["seeded_bc_crosscheck"]["result"],
                     "offset_s": round(plan["m2c_final_dispatch_offset_s"], 1),
                     "script_sha256": plan["script_sha256"][:16]})
    if write:
        ip = Path(AD, G["inv"])
        doc = {"schema": "stage-ad-inventory-1", "aa_inventory": AA_INV, "aa_inventory_sha256": AA_INV_SHA,
               "order": [o["set_id"] for o in out], "sets": [o["set_id"] for o in out], "excluded": excl,
               "seed_files": {k: v[0] for k, v in SEEDS.items()}, "t2run": T2RUN, "t2run_sha256": T2RUN_SHA,
               "run_worktree_head": inv["run_worktree_head"], "tool_sha256": aa_server.sha(__file__)}
        if group != "primary":
            doc["group"], doc["tag_prefix"] = G["marker"], G["prefix"]
        if ip.exists():
            old = json.load(open(ip))
            for k in ("sets", "order"):
                doc[k] = old[k] + [s for s in doc[k] if s not in old[k]]
            doc["excluded"] = [x for x in old["excluded"] if x["set_id"] not in doc["sets"]] + \
                [x for x in excl if x["set_id"] not in [y["set_id"] for y in old["excluded"]]]
        ip.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    print(json.dumps({"sets": out, "excluded": excl, "n_sets": len(out), "n_excluded": len(excl)}, indent=1))


def check(group="primary"):
    G = GROUPS[group]
    inv = json.load(open(AD + "/" + G["inv"]))
    seeds = {s: dict(render_seeds(s), src=s) for s in ("bge", "add")}
    aa = {r["case_draw"]: r for r in load_aa()["case_draws"]}
    bad, ok = [], []
    for sid in inv["sets"]:
        d = Path(AD, G["sets"], sid)
        p = json.load(open(d / "plan.json"))
        if p.get("group") != G["marker"] or p.get("tag_prefix", "ad") != G["prefix"]:
            bad.append({"set_id": sid, "error": "group marker / tag prefix in plan.json does not match group"})
            continue
        try:
            plan, text, diff = derive(aa[sid], seeds[p["seed_source"]], bool(p["helpers_name_cut_instance_signals"]),
                                      G["sets"])
        except ValueError as e:
            bad.append({"set_id": sid, "error": str(e)})
            continue
        probs = []
        if (d / "script.tcl").read_text() != text:
            probs.append("script.tcl differs from re-derivation")
        if (d / "script.diff").read_text() != diff:
            probs.append("script.diff differs")
        for k in ("script_sha256", "reference_sha256", "seed_file_sha256", "helper_lines_sha256", "seed_block_sha256",
                  "cut_lines_sha256", "limit_s", "watchdog_s"):
            if plan[k] != p[k]:
                probs.append("plan field %s differs" % k)
        (bad if probs else ok).append({"set_id": sid, "problems": probs} if probs else sid)
    print(json.dumps({"ok": not bad, "checked": ok, "problems": bad,
                      "t2run_sha256_ok": aa_server.sha(T2RUN) == T2RUN_SHA}, indent=1))


def attempts(sid, prefix="ad"):
    D = AD + "/calls"
    tags = sorted(set(os.path.basename(f).split(".")[0]
                      for f in glob.glob("%s/%s-%s-a*.call.started" % (D, prefix, sid))),
                  key=lambda t: int(t.rsplit("-a", 1)[1]))
    return tags


def one_call(tag, plan, head):
    D = AD + "/calls"
    r = {"tag": tag, "state": "running", "valid": None, "notes": [], "times": None}
    r["started"] = Path("%s/%s.call.started" % (D, tag)).read_text().strip()
    cj = "%s/%s.call.json" % (D, tag)
    if not os.path.exists(cj):
        return r
    call = json.load(open(cj))
    r["state"] = "ended"
    r["call"] = {k: call.get(k) for k in ("host", "start_utc", "end_utc", "runner_rc", "load_start", "load_end",
                                          "worktree_head", "worktree_clean")}
    n = r["notes"]
    res = aa_server.last_json("%s/%s.runner.out" % (D, tag))
    run_dir = res.get("run_dir") if isinstance(res, dict) else None
    if not res:
        n.append("no runner result")
    elif res.get("outcome") != "completed" or res.get("returncode") != 0:
        n.append("runner outcome %s rc %s" % (res.get("outcome"), res.get("returncode")))
    if call.get("runner_rc") != 0:
        n.append("runner_rc %s" % call.get("runner_rc"))
    if call.get("worktree_clean") != "yes" or call.get("worktree_head") != head:
        n.append("run worktree head/clean differs (%s, %s)" % (call.get("worktree_head"), call.get("worktree_clean")))
    if run_dir:
        r["run_dir"] = run_dir
        man = json.loads((Path(run_dir) / "manifest.json").read_text())
        if man.get("script") != plan["script"]:
            n.append("manifest script path differs")
        if man.get("script_sha256") != plan["script_sha256"]:
            n.append("manifest script sha256 differs from plan")
        if man.get("engine_jobs") != 8:
            n.append("engine_jobs %s" % man.get("engine_jobs"))
        wrp = Path(run_dir) / "width-readback.txt"
        if wrp.is_file():
            r["jobs_evidence"] = "width-readback.txt: " + " ".join(wrp.read_text().split())
            if "max_jobs=8" not in wrp.read_text().split():
                n.append("width readback not 8")
        else:
            try:
                con = (Path(run_dir) / "console.log").read_text(errors="replace")
            except OSError:
                con = ""
            vals = re.findall(r"^\s*proofgrid_max_jobs\s*=\s*(\S+)", con, re.M)
            r["jobs_evidence"] = "console.log proofgrid_max_jobs=%s" % ",".join(vals)
            if not vals or any(v != "8" for v in vals):
                n.append("console.log lacks proofgrid_max_jobs = 8")
        srcs = json.loads((Path(run_dir) / "sources.json").read_text())
        civ = [v for k, v in srcs.items() if k.endswith("/support/civ.tcl")]
        if civ != [plan["stored_civ_tcl_sha256"]]:
            n.append("civ.tcl sha256 differs from the reference run's")
        ev = aa_server.jl(Path(run_dir) / "events.jsonl")
        cuts = [e for e in ev if e.get("event") == "h_cut" and e.get("phase") == "after"]
        want = sorted("%s.%s" % (INST, o) for o in OUTPUTS)
        if not cuts or sorted(cuts[-1].get("stopats", "").split()) != want:
            n.append("cut readback is not the 8 rf_ram_if outputs")
        ha = [e for e in ev if e.get("event") == "h_assumes"]
        names = [a.split("::")[-1] for a in (ha[-1]["assumes"].split() if ha else [])]
        civn = sorted(x for x in names if x.startswith("civ_"))
        if civn != sorted(plan["seed_names"] + plan["helper_names"]) or len(names) - len(civn) != ENV_ASSUMES:
            n.append("assume roster differs from seeds + helpers + 5 environment assumptions")
        pol = [e for e in ev if e.get("event") == "proof_policy"]
        if not pol or pol[0].get("prove_time_limit") != "%ds" % plan["limit_s"]:
            n.append("proof_policy limit differs")
        r["times"], r["time_meta"] = aa_server.cut_times(run_dir)
        if r["time_meta"].get("error"):
            n.append(r["time_meta"]["error"])
    else:
        n.append("no run_dir")
    r["valid"] = not n
    return r


def collect(group="primary"):
    G = GROUPS[group]
    inv = json.load(open(AD + "/" + G["inv"]))
    out = []
    for sid in inv["order"]:
        plan = json.load(open(Path(AD, G["sets"], sid, "plan.json")))
        calls = [one_call(t, plan, inv["run_worktree_head"]) for t in attempts(sid, G["prefix"])]
        valid = [c for c in calls if c["valid"]]
        out.append({"set_id": sid, "case": plan["case"], "limit_s": plan["limit_s"],
                    "offset_s": plan["m2c_final_dispatch_offset_s"], "helpers": len(plan["helper_names"]),
                    "seeds": len(plan["seed_names"]), "seed_source": plan["seed_source"],
                    "attempts": calls, "result": valid[0] if valid else None, "results": valid,
                    "state": "valid" if valid else (calls[-1]["state"] + ("" if calls[-1]["state"] == "running"
                                                     else "-invalid") if calls else "not started")})
    print(json.dumps({"inventory": AD + "/" + G["inv"], "group": group, "tag_prefix": G["prefix"],
                      "excluded": inv["excluded"], "sets": out},
                     indent=1, sort_keys=True))


if __name__ == "__main__":
    cmd = sys.argv[1]
    argv = sys.argv[2:]
    ids = None
    if "--ids" in argv:
        ids = set(argv[argv.index("--ids") + 1].split(","))
    allow = "--allow-internal" in argv
    group = argv[argv.index("--group") + 1] if "--group" in argv else "primary"
    if group not in GROUPS:
        sys.exit("unknown group")
    if cmd == "plan":
        run(ids, allow, False, group)
    elif cmd == "build":
        run(ids, allow, True, group)
    elif cmd == "check":
        check(group)
    elif cmd == "collect":
        collect(group)
    else:
        sys.exit("unknown command")
