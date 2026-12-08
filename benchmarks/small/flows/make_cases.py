"""Write flows/cases/<case>/ (design + case.json) and flows/fixtures/<case>.json."""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SMALL = HERE.parent

BUDGETS = {"candidate": 60, "recheck": 60, "sst": 60, "target_retry": 120}
SETTINGS = {"watchdog_seconds": 900, "engine_jobs": 8}

CASES = [
    ("sync_fifo_data", {"AW": 4}, "hard"),
    ("sync_fifo_data", {"AW": 6}, "hard"),
    ("sync_fifo_data", {"AW": 8}, "hard"),
    ("credit_fifo_order", {"DEPTH": 16, "LAT": 2}, "moderate"),
    ("credit_fifo_order", {"DEPTH": 64, "LAT": 4}, "hard"),
    ("sync_fifo", {"AW": 6}, "control"),
]


def tag(params):
    return "_".join(f"{k}{v}" for k, v in params.items())


def module_span(src, name):
    m = re.search(rf"\bmodule\s+{name}\b", src)
    end = src.find("endmodule", m.start())
    return m.start(), end


def bake(src, top, params):
    start, end = module_span(src, top)
    body = src[start:end]
    for key, value in params.items():
        body, n = re.subn(rf"(parameter\s+int\s+{key}\s*=\s*)\d+", rf"\g<1>{value}", body, count=1)
        if n != 1:
            raise SystemExit(f"{top} has no parameter {key}")
    return src[:start] + body + src[end:]


ASSERTION = re.compile(r"\n[ \t]*(\w+)\s*:\s*assert\s+property\s*\(.*?\);[ \t]*(?=\n)", re.S)


def keep_only(src, target):
    names = [m.group(1) for m in ASSERTION.finditer(src)]
    if names.count(target) != 1:
        raise SystemExit(f"expected one assertion {target}, found {names}")
    out = ASSERTION.sub(lambda m: m.group(0) if m.group(1) == target else "", src)
    return re.sub(r"\n{3,}", "\n\n", out)


def oracle(bench, p):
    if bench == "sync_fifo_data":
        d = 2 ** p["AW"]
        m = 2 * d - 1
        return (f"(occ == ((wptr - rptr) & {m})) && (((wptr - rptr) & {m}) <= {d}) && "
                f"(!tracking || ((ahead < occ) && (u_mem.mem[(rptr + ahead) & {d - 1}] == tdata)))")
    if bench == "sync_fifo":
        d = 2 ** p["AW"]
        m = 2 * d - 1
        return f"(occ == ((wptr - rptr) & {m})) && (((wptr - rptr) & {m}) <= {d})"
    if bench == "credit_fifo_order":
        d, lat = p["DEPTH"], p["LAT"]
        pipe = " + ".join(f"u_ret.pipe[{i}]" for i in range(lat))
        parts = [
            f"(u_src.credits + u_fifo.count + {pipe} == {d})",
            f"(((u_fifo.wptr - u_fifo.rptr) & {d - 1}) == (u_fifo.count & {d - 1}))",
            "(((u_src.seq - expect_q) & 255) == (u_fifo.count & 255))",
        ] + [f"((((({i} - u_fifo.rptr) & {d - 1}) >= u_fifo.count)) || "
             f"(u_fifo.mem[{i}] == ((expect_q + (({i} - u_fifo.rptr) & {d - 1})) & 255)))" for i in range(d)]
        return " && ".join(parts)
    raise KeyError(bench)


SIGNALS = {
    "sync_fifo_data": ["occ", "wptr", "rptr", "tracking", "ahead", "tdata", "u_mem.mem"],
    "sync_fifo": ["occ", "wptr", "rptr"],
    "credit_fifo_order": ["u_src.credits", "u_fifo.count", "u_ret.pipe", "u_fifo.wptr", "u_fifo.rptr",
                          "u_src.seq", "expect_q", "u_fifo.mem"],
}


def main():
    (HERE / "cases").mkdir(exist_ok=True)
    (HERE / "fixtures").mkdir(exist_ok=True)
    index = []
    for bench, params, role in CASES:
        case = json.loads((SMALL / bench / "case.json").read_text())
        name = f"{bench}_{tag(params)}"
        src = (SMALL / bench / case["rtl"]).read_text()
        src = keep_only(bake(src, case["top"], params), case["target"])
        d = HERE / "cases" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "design.sv").write_text(src)
        manifest = {k: case[k] for k in ("top", "target", "clock", "reset")}
        manifest.update(rtl="design.sv", budgets=BUDGETS, settings=SETTINGS)
        (d / "case.json").write_text(json.dumps(manifest, indent=2) + "\n")
        fixture = {"candidates": [{"id": "h_oracle", "expression": oracle(bench, params),
                                   "rationale": "hand-written oracle helper (pipeline check only)",
                                   "signals": SIGNALS[bench]}]}
        (HERE / "fixtures" / f"{name}.json").write_text(json.dumps(fixture, indent=2) + "\n")
        index.append({"case": name, "benchmark": bench, "parameters": params, "role": role})
    (HERE / "cases" / "index.json").write_text(json.dumps(index, indent=2) + "\n")
    print("wrote", ", ".join(item["case"] for item in index))


if __name__ == "__main__":
    main()
