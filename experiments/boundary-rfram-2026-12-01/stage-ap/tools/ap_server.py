#!/usr/bin/env python3
"""Stage AP server-side tool (Python 3.9). Never calls the model. Jasper only through apcall.sh (launched elsewhere).

Uses the civ package of the Stage AP worktree (WT below, branch feat/rfram-helper-prompt-20261203) for request
building, admission and the R1 SST lines; the model client is not used here.

  python3 -I ap_server.py identity             byte-identity check: rebuild every stored round with the options
                                               off and compare request.json and the rendered prompt with the stored
                                               files (Part 1 and Part 2 rounds); prints JSON, exit 1 on a mismatch
  python3 -I ap_server.py regen-plan           Part 2: write runs/R1-<case>/script.tcl + plan.json (stored root SST
                                               script with its SST block replaced by serv_cti.sst_lines(...,
                                               state_flops=True); refuses unless the options-off block equals the
                                               stored block byte for byte)
  python3 -I ap_server.py regen-check          Part 2: read the six R1 runs; copy each export to runs/R1-<case>/;
                                               compare with the stored CTI on common signals; report debug.pc
  python3 -I ap_server.py build [--part 1|2]   write requests/<rid>/<variant>/{request.json,prompt.txt,meta.json}
                                               and requests/index-part<k>.json; Part 1 control must equal the stored
                                               request and prompt bytes, else nothing is written for that round
  python3 -I ap_server.py admit                admission + classification of every stored response
                                               (responses/<rid>/<variant>/attempt-<n>/response.json) -> results.json
  python3 -I ap_server.py p3-plan              Part 3: one proof per distinct PC-low-bit candidate -> runs/P3-<k>/
  python3 -I ap_server.py p3-collect           Part 3 outcomes -> p3.json
"""
import hashlib, json, os, re, shutil, sys
from pathlib import Path

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
A = Path(FP + "/artifacts/boundary-rfram-20261201")
AP = Path(os.environ.get("AP_ROOT", str(A / "stage-ap")))   # AP_ROOT only for the no-model pipeline rehearsal
WT = os.environ.get("AP_WT", FP + "/worktrees/rfram-stageap-0ef5890")
WT_HEAD = "0ef58908d41bbcdbd35851743f5ea9a3d03bca94"
RUNNER_WT = FP + "/worktrees/rfram-stageag-bd91ea3"
RUNNER_HEAD = "bd91ea3f5e1bf25a84f1f51ebffb3dd3a3a3230c"
sys.path.insert(0, WT + "/src")
from civ import claude_provider, serv_cti as cti, serv_helper_request as req, serv_hierarchy as h  # noqa: E402
from civ.generation import digest, json_bytes  # noqa: E402

ROUND_FILES = {1: ("root", "request.json", "model", "response.json"),
               2: ("child", "child-request.json", "child-model", "child-response.json"),
               3: ("batch3", "batch3-request.json", "batch3-model", "batch3-response.json"),
               4: ("batch4", "batch4-request.json", "batch4-model", "batch4-response.json")}
PART1 = [("stage-ae", "bge-5", "ae-g-bge-5", 2), ("stage-ae", "sb-5", "ae-g-sb-5", 1),
         ("stage-ae", "sb-5", "ae-g-sb-5", 2), ("stage-ag", "bge-6", "ag-g-bge-6", 2),
         ("stage-ag", "bge-7", "ag-g-bge-7", 3), ("stage-aj", "bge-8", "ag-g-bge-8", 2),
         ("stage-aj", "bge-9", "ag-g-bge-9", 2), ("stage-ak", "jalr-6", "ak-g-jalr-6", 1),
         ("stage-ak", "jalr-6", "ak-g-jalr-6", 3), ("stage-ak", "jalr-6", "ak-g-jalr-6", 4),
         ("stage-ak", "jalr-7", "ak-g-jalr-7", 1), ("stage-ak", "jalr-7", "ak-g-jalr-7", 3),
         ("stage-ak", "jalr-7", "ak-g-jalr-7", 4)]
PART2 = [("stage-ae", c + "-5", "ae-g-%s-5" % c, 1) for c in ("add", "xori", "andi", "slt", "srai", "jalr")]
VARIANTS = {1: ("control", "r2"), 2: ("r1", "r1r2")}
PC = "wrapper.uut.cpu.gen_debug.debug.pc"
PC_LIKE = ("gen_debug.debug.pc", "o_ibus_adr", "rvfi_pc_rdata", "rvfi_pc_wdata", "i_ibus_adr")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def rid(r):
    stage, case, cell, rnd = r
    return "%s-%s-r%d" % (stage.split("-")[1], case, rnd)


def cell_dir(r):
    return A / r[0] / "global" / r[1] / r[2]


def paths(r):
    level, request, model, response = ROUND_FILES[r[3]]
    d = cell_dir(r)
    return {"bundle": d / level / "request-bundle.json", "request": d / request, "prompt": d / model / "prompt.txt",
            "model_request": d / model / "request.json", "invocation": d / model / "invocation.json",
            "response": d / response, "level": d / level}


def jload(p):
    return json.loads(Path(p).read_bytes())


def write(p, data):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())


# ---------------------------------------------------------------------------------------------------- identity

def identity():
    rows, bad = [], 0
    for r in PART1 + PART2:
        p = paths(r)
        b = jload(p["bundle"])
        rq = req.rebuild(b)
        prompt = claude_provider.render_prompt(rq)
        row = {"rid": rid(r), "request_equal": rq.payload == p["request"].read_bytes(),
               "model_request_equal": rq.payload == p["model_request"].read_bytes(),
               "prompt_equal": prompt == p["prompt"].read_bytes(), "request_bytes": len(rq.payload),
               "prompt_bytes": len(prompt), "max_candidates": rq.max_candidates}
        bad += not (row["request_equal"] and row["model_request_equal"] and row["prompt_equal"])
        rows.append(row)
    print(json.dumps({"rounds": rows, "all_equal": bad == 0, "mismatches": bad}, indent=1))
    return 1 if bad else 0


# ---------------------------------------------------------------------------------------------------- Part 2 R1

def stored_sst(r):
    return paths(r)["level"] / "sst" / "script.tcl"


def sst_block(text, target, names):
    """(start, end) line indices of the stock SST block in a stored script: from `set target` through the closing
    brace before the report line; refuses unless sst_lines(options off) reproduces it byte for byte."""
    lines = text.split("\n")
    stock = cti.sst_lines(h.TARGETS[target], names)
    start = lines.index(stock[0])
    if lines[start:start + len(stock)] != stock:
        raise SystemExit("stored SST block differs from serv_cti.sst_lines with the options off")
    return start, start + len(stock), stock


def regen_plan():
    out = []
    for r in PART2:
        b = jload(paths(r)["bundle"])
        target = b["target"]["choice"]
        names = ["clock"] + list(b["cti"]["selected_names"])
        src = stored_sst(r)
        text = src.read_text()
        if sha(src) != b["cti"]["script_sha256"]:
            raise SystemExit("stored SST script sha differs from the bundle for %s" % rid(r))
        start, end, stock = sst_block(text, target, names)
        lines = text.split("\n")
        r1 = cti.sst_lines(h.TARGETS[target], names, state_flops=True)
        new = "\n".join(lines[:start] + r1 + lines[end:])
        run = "R1-" + r[1]
        d = AP / "runs" / run
        write(d / "script.tcl", new)
        plan = {"id": run, "kind": "part2_r1_sst_export", "rid": rid(r), "source_script": str(src),
                "source_sha256": sha(src), "script": str(d / "script.tcl"), "script_sha256": sha(d / "script.tcl"),
                "watchdog_s": 150, "engine_jobs": 2, "engine_jobs_note": "the stored SST ran at 2 engine jobs "
                "(its call.json); kept so the regenerated CTI is the same query",
                "runner_worktree": RUNNER_WT, "worktree_head": RUNNER_HEAD,
                "civ_tcl_sha256": sha(RUNNER_WT + "/support/civ.tcl"),
                "sst_lines_from": WT, "stock_block_lines": len(stock), "r1_block_lines": len(r1)}
        write(d / "plan.json", json.dumps(plan, indent=1))
        out.append(plan)
    print(json.dumps({"planned": [p["id"] for p in out]}, indent=1))
    return 0


def frames_of(vcd_text, length, names):
    s = h.vcd_samples(vcd_text, {h.TOP + "." + n for n in names}, length)
    return {n: [fr[h.TOP + "." + n] for fr in s] for n in names}


def allowed_names(vcd_text):
    b = list(h.BOUNDARIES.values())[0]
    return [x["path"] for x in req.vocabulary(vcd_text, b, "global")["allowed"]]


def regen_check():
    rows = []
    for r in PART2:
        run = "R1-" + r[1]
        d = AP / "runs" / run
        cj = AP / "calls" / (run + ".runner.out")
        row = {"run": run, "rid": rid(r)}
        if not cj.is_file():
            row["state"] = "not_run"
            rows.append(row)
            continue
        res = json.loads(cj.read_text())
        ev = res.get("events", [])
        row.update(outcome=res.get("outcome"), run_dir=res.get("run_dir"),
                   state_flops=[e for e in ev if e.get("event") == "sst_state_flops"],
                   signals_events=[e for e in ev if e.get("event") in ("sst_signals", "sst_signals_error")],
                   trace_info=[e for e in ev if e.get("event") == "sst_trace_info"])
        b = jload(paths(r)["bundle"])
        exp = Path(res["run_dir"]) / "cti-signals.vcd"
        kept = d / "cti-signals.vcd"
        if exp.is_file() and not kept.exists():
            shutil.copyfile(exp, kept)
        if not kept.is_file():
            row["state"] = "no_export"
            rows.append(row)
            continue
        new_t, old_t = kept.read_text(), Path(b["cti"]["export_file"]).read_text()
        length = int(row["trace_info"][0]["length"]) if row["trace_info"] else None
        row["length"] = length
        row["length_equal"] = length == b["cti"]["length"]
        on, nn = allowed_names(old_t), allowed_names(new_t)
        sel = list(b["cti"]["selected_names"])
        fo, fn = frames_of(old_t, b["cti"]["length"], on + sel), frames_of(new_t, length, nn + sel)
        common = sorted(set(fo) & set(fn))
        diff = [n for n in common if fo[n] != fn[n]]
        row.update(vocab_stored=len(on), vocab_r1=len(nn), vocab_added=len(set(nn) - set(on)),
                   vocab_lost=sorted(set(on) - set(nn)), common=len(common), common_differ=diff[:20],
                   cti_equal_on_common=not diff and row["length_equal"],
                   export_bytes_stored=len(old_t), export_bytes_r1=len(new_t), export_sha256=sha(kept),
                   pc_values=fn.get(PC), pc_low_prefix=[None if v is None or set(v) - {"0", "1"} else int(v, 2) & 3
                                                        for v in (fn.get(PC) or [])[:b["cti"]["prefix_frames"]]])
        row["pc_misaligned"] = any(x not in (0, None) for x in row["pc_low_prefix"]) if row["pc_low_prefix"] else None
        row["state"] = "checked"
        rows.append(row)
    write(AP / "regen.json", json.dumps(rows, indent=1))
    print(json.dumps(rows, indent=1))
    return 0


def r1_bundle(r):
    """The stored root bundle with its cti bound to the regenerated R1 export (same trace id and length)."""
    b = jload(paths(r)["bundle"])
    reg = {x["run"]: x for x in json.loads((AP / "regen.json").read_text())}["R1-" + r[1]]
    if reg.get("state") != "checked" or not reg.get("cti_equal_on_common"):
        raise SystemExit("R1 export of %s is not checked equal on common signals: %s" % (rid(r), reg.get("state")))
    res = json.loads((AP / "calls" / ("R1-%s.runner.out" % r[1])).read_text())
    kept = AP / "runs" / ("R1-" + r[1]) / "cti-signals.vcd"
    ev = [e for e in res["events"] if e.get("event") == "sst_trace_info"][0]
    run_id, ssha = res["run_id"], sha(AP / "runs" / ("R1-" + r[1]) / "script.tcl")
    label = json.loads((Path(res["run_dir"]) / "manifest.json").read_text())["label"]
    b["cti"].update(run_id=run_id, label=label,
                    script_sha256=ssha, trace_id=ev["trace_id"], export_file=str(kept),
                    export_sha256=sha(kept), export_bytes=kept.stat().st_size)
    b["bindings"].update(sst_run_id=run_id, sst_script_sha256=ssha)
    return b


# ---------------------------------------------------------------------------------------------------- build

def build(parts):
    for part in parts:
        index = []
        for r in (PART1 if part == 1 else PART2):
            p = paths(r)
            stock_b = jload(p["bundle"])
            stock_rq = req.rebuild(stock_b)
            stock_prompt = claude_provider.render_prompt(stock_rq)
            if part == 1 and (stock_rq.payload != p["request"].read_bytes()
                              or stock_prompt != p["prompt"].read_bytes()):
                print("REFUSED %s: options-off rebuild differs from the stored request/prompt" % rid(r))
                continue
            base = stock_b if part == 1 else r1_bundle(r)
            inv = jload(p["invocation"])
            for v in VARIANTS[part]:
                b = json.loads(json.dumps(base))
                if v in ("r2", "r1r2"):
                    b["anomaly_listing"] = req.ANOMALY_LISTING
                rq = req.rebuild(b)
                prompt = claude_provider.render_prompt(rq)
                ctx = json.loads(rq.payload)["context"]
                d = AP / "requests" / rid(r) / v
                write(d / "request.json", rq.payload)
                write(d / "prompt.txt", prompt)
                meta = {"rid": rid(r), "variant": v, "part": part, "stage": r[0], "cell": r[2], "round": r[3],
                        "case_id": json.loads(stock_rq.payload)["context"]["case"]["case_id"],
                        "target": stock_b["target"]["choice"],
                        "request_sha256": digest(rq.payload), "request_bytes": len(rq.payload),
                        "prompt_sha256": digest(prompt), "prompt_bytes": len(prompt),
                        "max_candidates": rq.max_candidates, "vocabulary_allowed": len(ctx["vocabulary"]["allowed"]),
                        "trace_json_bytes": len(json_bytes(ctx["trace"])),
                        "vocabulary_json_bytes": len(json_bytes(ctx["vocabulary"])),
                        "stock_prompt_bytes": len(stock_prompt), "stock_request_sha256": digest(stock_rq.payload),
                        "stored_prompt_sha256": sha(p["prompt"]), "stored_request_sha256": sha(p["request"]),
                        "equals_stored_request": rq.payload == p["request"].read_bytes(),
                        "equals_stored_prompt": prompt == p["prompt"].read_bytes(),
                        "stored_session_mode": inv.get("session_mode"), "stored_model": inv.get("requested_model"),
                        "stored_effort": inv.get("effort"), "stored_timeout_seconds": inv.get("timeout_seconds"),
                        "iteration": r[3]}
                if v == "control" and not (meta["equals_stored_request"] and meta["equals_stored_prompt"]):
                    raise SystemExit("control of %s is not byte-identical to the stored request" % rid(r))
                write(d / "meta.json", json.dumps(meta, indent=1))
                index.append(meta)
        write(AP / "requests" / ("index-part%d.json" % part), json.dumps(index, indent=1))
        print(json.dumps({"part": part, "requests": len(index),
                          "rows": [(m["rid"], m["variant"], m["request_bytes"], m["prompt_bytes"], m["max_candidates"],
                                    m["vocabulary_allowed"], m["equals_stored_request"]) for m in index]}))
    return 0


# ---------------------------------------------------------------------------------------------------- evaluation

class Unknown(Exception):
    pass


def _lit(text):
    m = re.fullmatch(r"([0-9]*)'[sS]?([bBoOdDhH])([0-9a-fA-FxXzZ?_]+)", text)
    if m is None:
        return int(text.replace("_", "")), 32
    digits = m.group(3).replace("_", "")
    if re.search(r"[xXzZ?]", digits):
        raise Unknown("x/z literal")
    v = int(digits, {"b": 2, "o": 8, "d": 10, "h": 16}[m.group(2).lower()])
    return v, int(m.group(1)) if m.group(1) else 32


BIN = [("||",), ("&&",), ("|",), ("^", "~^", "^~"), ("&",), ("==", "!=", "===", "!=="), ("<", "<=", ">", ">="),
       ("<<", ">>", "<<<", ">>>"), ("+", "-"), ("*", "/", "%"), ("**",)]


class Parser:
    """A small evaluator for the admitted helper grammar (constant selects, literals, operators, ?:), over one
    frame {top-relative name: raw MSB-first value}. Widths follow the declared widths and Verilog's max-width rule
    approximately; values are unsigned. An x/z or absent value raises Unknown. Also records low-bit uses of a
    PC-like name (Stage AO's 'PC low-bit' class): selects [0]/[1]/[1:0], & with a mask whose low two bits differ
    from the rest, % 2/4, << 30/31."""

    def __init__(self, expr, frame, rows):
        self.t = [(k, x) for k, x, _, _ in req._lex(expr)]
        self.i, self.frame, self.rows, self.low = 0, frame, rows, set()

    def peek(self):
        return self.t[self.i][1] if self.i < len(self.t) else None

    def take(self):
        self.i += 1
        return self.t[self.i - 1]

    def parse(self):
        v = self.cond()
        if self.i != len(self.t):
            raise ValueError("trailing tokens")
        return v

    def cond(self):
        c = self.binary(0)
        if self.peek() == "?":
            self.take()
            a = self.cond()
            if self.take()[1] != ":":
                raise ValueError("expected :")
            b = self.cond()
            return a if c["v"] else b
        return c

    def binary(self, level):
        if level == len(BIN):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek() in BIN[level]:
            op = self.take()[1]
            right = self.binary(level + 1)
            left = self.apply(op, left, right)
        return left

    def apply(self, op, a, b):
        w = max(a["w"], b["w"])
        m = (1 << w) - 1
        x, y = a["v"], b["v"]
        for side, other in ((a, b), (b, a)):
            if side.get("pc") and other.get("lit") is not None:
                L = other["lit"]
                rest = L >> 2
                if op == "&" and (0 < L <= 3 or ((L & 3) == 0 and rest > 0 and rest & (rest + 1) == 0)):
                    self.low.add("%s & %s" % (side["pc"], hex(L)))    # keeps the low bits, or clears only them
                if op == "%" and side is a and L in (2, 4):
                    self.low.add("%s %% %d" % (side["pc"], L))
                if op in ("<<", "<<<") and side is a and L in (30, 31):
                    self.low.add("%s << %d" % (side["pc"], L))
        r = {"||": lambda: int(bool(x) or bool(y)), "&&": lambda: int(bool(x) and bool(y)),
             "|": lambda: x | y, "^": lambda: x ^ y, "~^": lambda: ~(x ^ y) & m, "^~": lambda: ~(x ^ y) & m,
             "&": lambda: x & y, "==": lambda: int(x == y), "!=": lambda: int(x != y), "===": lambda: int(x == y),
             "!==": lambda: int(x != y), "<": lambda: int(x < y), "<=": lambda: int(x <= y), ">": lambda: int(x > y),
             ">=": lambda: int(x >= y), "<<": lambda: (x << y) & ((1 << a["w"]) - 1),
             "<<<": lambda: (x << y) & ((1 << a["w"]) - 1), ">>": lambda: x >> y, ">>>": lambda: x >> y,
             "+": lambda: (x + y) & m, "-": lambda: (x - y) & m, "*": lambda: (x * y) & m,
             "/": lambda: x // y if y else None, "%": lambda: x % y if y else None, "**": lambda: (x ** y) & m}[op]()
        if r is None:
            raise Unknown("division by zero")
        w1 = 1 if op in ("||", "&&", "==", "!=", "===", "!==", "<", "<=", ">", ">=") else \
            a["w"] if op in ("<<", ">>", "<<<", ">>>") else w
        pc = a.get("pc") if op in ("+", "-") and a.get("pc") and b.get("lit") is not None else None
        return {"v": r, "w": w1, "pc": pc}

    def unary(self):
        k, x = self.t[self.i]
        if x in ("!", "~", "-", "+", "&", "|", "^", "~&", "~|", "~^", "^~"):
            self.take()
            a = self.unary()
            m = (1 << a["w"]) - 1
            v = a["v"]
            r = {"!": (int(not v), 1), "~": (~v & m, a["w"]), "-": ((-v) & m, a["w"]), "+": (v, a["w"]),
                 "&": (int(v == m), 1), "|": (int(v != 0), 1), "^": (bin(v).count("1") & 1, 1),
                 "~&": (int(v != m), 1), "~|": (int(v == 0), 1), "~^": (1 - (bin(v).count("1") & 1), 1),
                 "^~": (1 - (bin(v).count("1") & 1), 1)}[x]
            return {"v": r[0], "w": r[1]}
        return self.primary()

    def primary(self):
        k, x = self.take()
        if x == "(":
            v = self.cond()
            if self.take()[1] != ")":
                raise ValueError("expected )")
            return v
        if k in ("based", "unbased", "decimal"):
            v, w = _lit(x)
            return {"v": v, "w": w, "lit": v}
        if k == "ident":
            name = x
            while self.peek() == "." and self.i + 1 < len(self.t) and self.t[self.i + 1][0] == "ident":
                self.take()
                name += "." + self.take()[1]
            raw = self.frame.get(name)
            row = self.rows.get(name, {})
            pcl = name if name.endswith(PC_LIKE) else None
            sel = None
            if self.peek() == "[":
                self.take()
                hi = int(self.take()[1])
                lo = hi
                if self.peek() == ":":
                    self.take()
                    lo = int(self.take()[1])
                self.take()
                sel = (hi, lo)
                if pcl and min(hi, lo) <= 1:
                    self.low.add("%s[%d:%d]" % (pcl, hi, lo))
            if raw is None or set(raw) - {"0", "1"}:
                raise Unknown("value of %s unknown" % name)
            v, w = int(raw, 2), len(raw)
            if sel:
                base = row.get("lsb") or 0
                hi, lo = sorted(sel, reverse=True)
                v, w = (v >> (lo - base)) & ((1 << (hi - lo + 1)) - 1), hi - lo + 1
                pcl = None
            return {"v": v, "w": w, "pc": pcl}
        raise ValueError("unexpected token %r" % x)


def low_bit_forms(expr, rows):
    """PC low-bit forms found syntactically (values unneeded): evaluate on an all-zero frame."""
    zero = {n: "0" * r["width"] for n, r in rows.items()}
    p = Parser(expr, zero, rows)
    try:
        p.parse()
    except (Unknown, ValueError, IndexError):
        pass
    return sorted(p.low)


def blocks(expr, ctx):
    """'yes' if false on some prefix frame of the request's trace, 'no' if true on all, else 'unknown: ...'."""
    rows = {r["path"]: r for r in ctx["vocabulary"]["allowed"]}
    tr = ctx["trace"]
    outs = []
    for fr, role in zip(tr["frames"], tr["frame_roles"]):
        if role != "prefix":
            continue
        frame = dict(fr["dut_internal"])
        frame.update(fr.get("target_and_boundary", {}))
        try:
            outs.append(Parser(expr, frame, rows).parse()["v"])
        except Unknown as e:
            outs.append("unknown: %s" % e)
        except (ValueError, IndexError) as e:
            outs.append("unknown: parse %s" % e)
    if any(o == 0 for o in outs):
        return "yes", outs
    if all(isinstance(o, int) for o in outs):
        return "no", outs
    return "unknown", outs


def admit_all():
    results = []
    for part in (1, 2):
        ip = AP / "requests" / ("index-part%d.json" % part)
        if not ip.is_file():
            continue
        for m in json.loads(ip.read_text()):
            d = AP / "requests" / m["rid"] / m["variant"]
            rdir = AP / "responses" / m["rid"] / m["variant"]
            attempts = sorted(rdir.glob("attempt-*")) if rdir.is_dir() else []
            row = {"rid": m["rid"], "variant": m["variant"], "part": part, "attempts": [a.name for a in attempts]}
            used = None
            for a in attempts:
                st = jload(a / "status.json") if (a / "status.json").is_file() else {}
                row.setdefault("status", []).append({a.name: st.get("outcome")})
                if (a / "response.json").is_file() and (a / "response.json").stat().st_size:
                    used = a
            if used is None:
                row["outcome"] = "no_response"
                results.append(row)
                continue
            ctx = json.loads((d / "request.json").read_bytes())["context"]
            rows = {r["path"]: r for r in ctx["vocabulary"]["allowed"]}
            adm = req.admit(d / "request.json", used / "response.json")
            write(used / "admission.json", json_bytes(adm))
            cands = []
            for c in adm["candidates"]:
                forms = low_bit_forms(c["expression"], rows)
                blk, outs = blocks(c["expression"], ctx) if c["verdict"] == "admitted_for_gate" else ("n/a", [])
                cands.append({"id": c["id"], "verdict": c["verdict"], "expression": c["expression"],
                              "pc_low_bit": bool(forms), "pc_low_bit_forms": forms, "blocks_cti": blk,
                              "prefix_values": outs, "references_pc_like": sorted(
                                  {n for n in c.get("referenced", []) if n.endswith(PC_LIKE)})})
            resp = jload(used / "response.json")
            rat = {c.get("id"): c.get("rationale") for c in resp.get("candidates", [])}
            for c in cands:
                c["rationale"] = rat.get(c["id"])
            row.update(outcome=adm["outcome"], used_attempt=used.name, n_candidates=len(cands), candidates=cands,
                       pc_low_bit_candidate=any(c["pc_low_bit"] for c in cands),
                       pc_low_bit_blocking=any(c["pc_low_bit"] and c["blocks_cti"] == "yes" for c in cands))
            results.append(row)
    write(AP / "results.json", json.dumps(results, indent=1))
    print(json.dumps({"rows": len(results), "with_response": sum(r.get("outcome") != "no_response" for r in results)}))
    return 0


# ---------------------------------------------------------------------------------------------------- Part 3

def round_of(rid_):
    for r in PART1 + PART2:
        if rid(r) == rid_:
            return r
    raise KeyError(rid_)


def proof_template(r):
    """Any stored direct helper proof of the same cell (same prepared design; only the assert line differs)."""
    for t in sorted(cell_dir(r).glob("*/h-proof-*/script.tcl")):
        text = t.read_text()
        if text.count("\nassert -name civ_gh_1 {") == 1 and "set_prove_time_limit 60s\n" in text:
            return t, text
    raise SystemExit("no direct helper proof template in %s" % cell_dir(r))


def p3_plan():
    if (AP / "p3-plan.json").exists():
        print("refused: p3-plan.json exists; Part 3 is planned once, after every model call of Parts 1 and 2 ended")
        return 1
    res = json.loads((AP / "results.json").read_text())
    seen, plans = {}, []
    for row in res:
        for c in row.get("candidates", []):
            if not (c["pc_low_bit"] and c["verdict"] == "admitted_for_gate"):
                continue
            r = round_of(row["rid"])
            b = jload(paths(r)["bundle"])
            earlier = [x["expression"] for x in (b.get("refinement") or {}).get("assumed_helpers", [])]
            key = (r[2], tuple(earlier), c["expression"])
            if key in seen:
                seen[key]["sources"].append([row["rid"], row["variant"], c["id"]])
                continue
            t, text = proof_template(r)
            lines = text.split("\n")
            ai = [i for i, l in enumerate(lines) if l.startswith("assert -name civ_gh_1 {")][0]
            new = lines[:ai] + ["assume -name civ_gh_cert_%d {%s}" % (k, e) for k, e in enumerate(earlier, 1)] + \
                ["assert -name civ_gh_1 {%s}" % c["expression"]] + lines[ai + 1:]
            k = len(plans) + 1
            d = AP / "runs" / ("P3-%02d" % k)
            write(d / "script.tcl", "\n".join(new))
            plan = {"id": "P3-%02d" % k, "kind": "part3_direct_proof", "cell": r[2], "rid": row["rid"],
                    "expression": c["expression"], "assumed_earlier_helpers": len(earlier),
                    "sources": [[row["rid"], row["variant"], c["id"]]], "template": str(t),
                    "template_sha256": sha(t), "script": str(d / "script.tcl"), "script_sha256": sha(d / "script.tcl"),
                    "limit_s": 60, "watchdog_s": 150, "engine_jobs": 8, "runner_worktree": RUNNER_WT,
                    "worktree_head": RUNNER_HEAD, "civ_tcl_sha256": sha(RUNNER_WT + "/support/civ.tcl")}
            seen[key] = plan
            plans.append(plan)
    for p in plans:
        write(AP / "runs" / p["id"] / "plan.json", json.dumps(p, indent=1))
    write(AP / "p3-plan.json", json.dumps(plans, indent=1))
    print(json.dumps({"planned": [(p["id"], p["cell"], p["sources"]) for p in plans]}, indent=1))
    return 0


def p3_collect():
    plans = json.loads((AP / "p3-plan.json").read_text())
    rows = []
    for p in plans:
        out = AP / "calls" / (p["id"] + ".runner.out")
        row = dict(p)
        if not out.is_file():
            row["outcome"] = "not_run"
        else:
            res = json.loads(out.read_text())
            ev = [e for e in res.get("events", []) if e.get("event") == "property" and e.get("property") == "civ_gh_1"]
            st, why = cti.native_status(ev)
            row.update(runner_outcome=res.get("outcome"), native=ev,
                       outcome={"proven": "proved", "refuted": "refuted", "pending": "undecided"}.get(st, "error"),
                       why=why, time_s=ev[0].get("time") if ev else None)
        rows.append(row)
    write(AP / "p3.json", json.dumps(rows, indent=1))
    print(json.dumps([(r["id"], r["cell"], r["outcome"], r.get("time_s")) for r in rows], indent=1))
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    import subprocess
    head = subprocess.run(["git", "-C", WT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", WT, "status", "--porcelain"], capture_output=True, text=True).stdout.strip()
    if "AP_WT" not in os.environ and (head != WT_HEAD or dirty):
        print("refused: %s is not %s clean (head %s, dirty %r)" % (WT, WT_HEAD, head, dirty[:200]))
        return 3
    if cmd == "identity":
        return identity()
    if cmd == "regen-plan":
        return regen_plan()
    if cmd == "regen-check":
        return regen_check()
    if cmd == "build":
        parts = [int(argv[argv.index("--part") + 1])] if "--part" in argv else [1, 2]
        return build(parts)
    if cmd == "admit":
        return admit_all()
    if cmd == "p3-plan":
        return p3_plan()
    if cmd == "p3-collect":
        return p3_collect()
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
