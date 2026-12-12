#!/usr/bin/env python3
"""Independent round-trip reader for raw-index.csv (stdlib only).

Takes from each CSV row only: file, field, operands, formula; re-opens every cited file, re-reads every cited field
and recomputes the shown value. It shares no code with raw_book.py on purpose.

    python3 -I <tools>/raw_verify.py raw-index.csv [--root ROOT]

ROOT holds all8-rerun-2026-12-07/ (default: the workspace two levels above this file, or experiments/ of the
repository when the tools sit in report/all8-rerun-2026-12-07/tools/).

Pointer syntax (relative to the file named in the row):
  *.json        /a/b/0           JSON pointer (RFC 6901; ~1 = '/', ~0 = '~'); a segment [k=v] selects the single
                                 list element whose field k equals v
  *.jsonl       line:N/a/b       the N-th line (1-based) of the file, then a JSON pointer into it
  *.jsonl       lines:all        every non-empty line of the file, each parsed as JSON, as a list
  *.out         /a/b             the JSON object that starts at the first '{' of the file
  *.txt         unit:NAME#K      the K-th whitespace-separated token (1-based) of the line whose first token is NAME
"""

import csv
import datetime
import decimal
import json
import os
import re
import sys

LIMIT = 1800.0
DASH = "—"


class VerifyError(Exception):
    pass


_cache = {}


def _load(path):
    if path in _cache:
        return _cache[path]
    if not os.path.isfile(path):
        raise VerifyError("cited file does not exist: %s" % path)
    with open(path) as f:
        text = f.read()
    if path.endswith(".jsonl"):
        obj = text.split("\n")
    elif path.endswith(".out"):
        obj = json.loads(text[text.index("{"):])
    elif path.endswith(".txt"):
        obj = text.split("\n")
    else:
        obj = json.loads(text)
    _cache[path] = obj
    return obj


def _walk(obj, pointer, where):
    if pointer in ("", "/"):
        return obj
    if not pointer.startswith("/"):
        raise VerifyError("%s: pointer must start with '/': %r" % (where, pointer))
    for raw in pointer[1:].split("/"):
        if raw.startswith("[") and raw.endswith("]") and "=" in raw:
            k, v = raw[1:-1].split("=", 1)
            if not isinstance(obj, list):
                raise VerifyError("%s: selector %s on a non-list" % (where, raw))
            hits = [e for e in obj if isinstance(e, dict) and str(e.get(k)) == v]
            if len(hits) != 1:
                raise VerifyError("%s: selector %s matches %d elements" % (where, raw, len(hits)))
            obj = hits[0]
            continue
        seg = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(obj, list):
            obj = obj[int(seg)]
        elif isinstance(obj, dict):
            if seg not in obj:
                raise VerifyError("%s: key %r not found" % (where, seg))
            obj = obj[seg]
        else:
            raise VerifyError("%s: cannot descend into %r with %r" % (where, type(obj).__name__, seg))
    return obj


def read_field(root, rel, pointer):
    path = os.path.join(root, rel)
    obj = _load(path)
    where = "%s %s" % (rel, pointer)
    if rel.endswith(".jsonl"):
        if pointer == "lines:all":
            return [json.loads(line) for line in obj if line.strip()]
        head, _, rest = pointer.partition("/")
        if not head.startswith("line:"):
            raise VerifyError("%s: jsonl pointer must start with line:N" % where)
        line = obj[int(head[5:]) - 1]
        return _walk(json.loads(line), "/" + rest if rest else "", where)
    if rel.endswith(".txt"):
        if not pointer.startswith("unit:") or "#" not in pointer:
            raise VerifyError("%s: text pointer must be unit:NAME#K" % where)
        name, k = pointer[5:].split("#")
        lines = [l for l in obj if l.split() and l.split()[0] == name]
        if len(lines) != 1:
            raise VerifyError("%s: %d lines start with %s" % (where, len(lines), name))
        return lines[0].split()[int(k) - 1]
    return _walk(obj, pointer, where)


# ---------------------------------------------------------------- formulas (written independently of raw_book)

def _whole(x):
    if x is None:
        return DASH
    x = float(x)
    if x > LIMIT:
        return DASH
    return "{:,}".format(int(x + 0.5))


def _credit(c):
    if not isinstance(c, dict):
        raise VerifyError("credit operand is not an object")
    if c.get("credited") is True:
        return _whole(c["offset_seconds"])
    if c.get("label") == "abstract_cex_unresolved":
        return "false cex"
    return DASH


def _fate(v):
    m = {"proved_global": "proved", "pending_global": "still unproved at 60 s", "refuted_global": "refuted",
         None: "rejected before proof"}
    if v not in m:
        raise VerifyError("unknown direct verdict %r" % v)
    return m[v]


def _verdict(v):
    m = {"proved_global": "certified", "refuted_global": "refuted", "pending_global": "pending"}
    if v not in m:
        raise VerifyError("unknown helper-proof verdict %r" % v)
    return m[v]


_VERDICT = re.compile(r'The property "[^"]*\.o_(rd|pc)_wdata_match" was (\w+) in ')
_TARGET = {"rd": "o_rd_wdata_match", "pc": "o_pc_wdata_match", "RD": "o_rd_wdata_match", "PC": "o_pc_wdata_match"}


def _need(row, event, where, **kw):
    if not isinstance(row, dict) or row.get("event") != event:
        raise VerifyError("%s: expected an event %r, got %r" % (where, event, row if not isinstance(row, dict)
                                                                 else row.get("event")))
    for k, v in kw.items():
        if row.get(k) != v:
            raise VerifyError("%s: %s is %r, expected %r" % (where, k, row.get(k), v))
    return row


def _utc_seconds(s):
    """Seconds since the epoch of an ISO-8601 UTC text such as 2026-12-08T09:40:42.691693+00:00."""
    s = s.replace("Z", "").replace("+00:00", "")
    dt = datetime.datetime.strptime(s.split(".")[0], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)
    frac = s.split(".")[1] if "." in s else ""
    return dt.timestamp() + (float("0." + frac) if frac else 0.0)


def _d1h(x):
    """One decimal, half up, rounded once (as the generated tables)."""
    return "{:,}".format(decimal.Decimal(repr(float(x))).quantize(decimal.Decimal("0.1"),
                                                                   rounding=decimal.ROUND_HALF_UP))


def _stamp_raw(prop, vals):
    """Determination stamp of a final proof: dispatch (case clock) + (verdict line t - wrapper_start t).
    vals = [verdict-line row, wrapper_start row, dispatch_t]."""
    v, w, f = vals[0], vals[1], vals[2]
    _need(w, "wrapper_start", "stamp")
    _need(v, "log", "stamp")
    m = _VERDICT.search(v.get("line", ""))
    if not m or m.group(1) != prop.lower():
        raise VerifyError("stamp: the cited line is not a verdict line for %s" % prop)
    if m.group(2) != "proven":
        raise VerifyError("stamp: verdict %r, not proven" % m.group(2))
    return float(f) + (float(v["t"]) - float(w["t"]))


def _bh_raw(kind, prop, vals):
    """(BH-alone seconds or None, operands used). kind 'stamp' uses 3 operands, 'cred' 1 (the credited object)."""
    if kind == "stamp":
        return _stamp_raw(prop, vals[:3]), 3
    if kind == "cred":
        d = vals[0]
        return (float(d[prop]["t"]) if prop in d else None), 1
    raise VerifyError("unknown BH source %r" % kind)


def _session(prop, vals):
    """BH-S session seconds at the determination stamp, or None if the property is not proven.
    vals = [last property row of the target, manifest.json] or those two + the first cf_determined row."""
    pr = _need(vals[0], "property", "session")
    if _TARGET[prop] not in str(pr.get("property", "")):
        raise VerifyError("session: property row is not %s" % prop)
    if pr.get("status") != "proven":
        return None
    man, det = vals[1], _need(vals[2], "cf_determined", "session")
    if _TARGET[prop] not in str(det.get("property", "")) or det.get("status") != "proven":
        raise VerifyError("session: determination row is not a proven %s" % prop)
    start = _utc_seconds(man["created_utc"]) + float(man.get("queue_seconds") or 0.0)
    return float(det["epoch_ms"]) / 1000.0 - start


def compute(formula, vals):
    name, _, arg = formula.partition(":")
    if name == "b0":
        t = vals[0]
        v = t.get("determined_seconds_from_anchor")
        if t.get("label") in ("proven", "proved") and v is not None and float(v) <= LIMIT:
            return _whole(v)
        return DASH
    if name == "stamp":
        return _whole(_stamp_raw(arg, vals))
    if name == "bhs2":  # bhs2:T:kind:prop
        T, kind, prop = arg.split(":")
        T = float(T)
        bh, k = _bh_raw(kind, prop, vals)
        if bh is not None and bh <= T:
            return _whole(bh)
        s = _session(prop, vals[k:])
        return DASH if s is None else _whole(T + s)
    if name == "bhsplus2":  # bhsplus2:kind:prop
        kind, prop = arg.split(":")
        bh, k = _bh_raw(kind, prop, vals)
        if bh is not None and bh <= 600.0:
            return _whole(bh)
        c = vals[k].get(prop) or {}
        return _whole(c["case_s"]) if c.get("credited") is True else DASH
    if name == "pool_phase":
        man, mk = vals[0], _need(vals[1], "cf_mark", "pool_phase", mark="prove_start")
        start = _utc_seconds(man["created_utc"]) + float(man.get("queue_seconds") or 0.0)
        return _d1h(float(mk["epoch_ms"]) / 1000.0 - start)
    if name == "replay_ev":  # vals = [last property row, script_start mark, first cf_determined row]
        pr = _need(vals[0], "property", "replay")
        if _TARGET[arg] not in str(pr.get("property", "")):
            raise VerifyError("replay: property row is not %s" % arg)
        if pr.get("status") != "proven":
            return "not proved in 300 s"
        ss = _need(vals[1], "cf_mark", "replay", mark="script_start")
        det = _need(vals[2], "cf_determined", "replay")
        if _TARGET[arg] not in str(det.get("property", "")) or det.get("status") != "proven":
            raise VerifyError("replay: determination row is not a proven %s" % arg)
        return _d1h(float((decimal.Decimal(str(det["epoch_ms"])) - decimal.Decimal(str(ss["epoch_ms"]))) / 1000))
    if name == "join_key":
        return ", ".join(str(e[arg]) for e in vals[0])
    if name == "sec":
        return _whole(vals[0])
    if name == "listing_sec":
        t = vals[0]
        return DASH if t == DASH else _whole(float(t))
    if name == "credit":
        return _credit(vals[0])
    if name == "credited_obj":
        d = vals[0]
        if arg not in d:
            return DASH
        return _whole(d[arg]["t"])
    if name == "bhs":
        T = float(arg)
        bh = vals[0]
        if bh is not None and float(bh) <= T:
            return _whole(bh)
        if len(vals) < 2:
            raise VerifyError("bhs: BH time above T but no session operand")
        r = vals[1]
        return _whole(T + float(r["session_s"])) if r.get("proved") is True else DASH
    if name == "bhsplus":
        bh = vals[0]
        if bh is not None and float(bh) <= 600.0:
            return _whole(bh)
        if len(vals) < 2:
            raise VerifyError("bhsplus: BH time above 600 but no cell operand")
        c = vals[1].get(arg) or {}
        return _whole(c["case_s"]) if c.get("credited") is True else DASH
    if name == "diff":
        return _whole(float(vals[0]) - float(vals[1]))
    if name == "cex_incomplete":
        if any(isinstance(v, dict) and v.get("label") == "abstract_cex_unresolved" for v in vals):
            return "not complete (false cex)"
        raise VerifyError("cex_incomplete: no operand carries abstract_cex_unresolved")
    if name == "count_contract_rounds":  # vals[0] = every event of a guard.jsonl
        if not isinstance(vals[0], list):
            raise VerifyError("count_contract_rounds: operand is not a list of events")
        return str(len([e for e in vals[0] if isinstance(e, dict) and e.get("event") == "turn_start"
                        and e.get("kind") == "contract"]))
    if name == "len":
        return str(len(vals[0]))
    if name == "count_eq":
        d = vals[0]
        return str(sum(1 for v in d.values() if (v.get("verdict") if isinstance(v, dict) else v) == arg))
    if name == "len_with":
        return str(sum(1 for e in vals[0] if isinstance(e, dict) and e.get(arg)))
    if name == "dec1":
        return "{:,.1f}".format(float(vals[0]))
    if name == "dec2":
        return "{:,.2f}".format(float(vals[0]))
    if name == "int":
        return str(int(vals[0]))
    if name == "str":
        return str(vals[0])
    if name == "join":
        return ", ".join(vals[0])
    if name == "replay":
        r = vals[0]
        return "{:,.1f}".format(float(r["session_s"])) if r.get("proved") is True else "not proved in 300 s"
    if name == "fate":
        return _fate(vals[0])
    if name == "verdict":
        return _verdict(vals[0])
    if name == "low2":
        return str(vals[0])[-2:]
    if name == "pool_t":
        return "{:,.1f}".format(float(str(vals[0]).rsplit("@", 1)[1]))
    if name == "final_start":
        f = vals[0]
        return _whole(f["dispatch_offset"]) if f.get("launched") is True else "none (%s)" % f.get("reason")
    if name == "dispatch_or_none":
        return "none" if vals[0] is None else _whole(vals[0])
    raise VerifyError("unknown formula %r" % formula)


def verify_rows(rows, root):
    """Returns (checked, [mismatch strings])."""
    _cache.clear()
    bad = []
    n = 0
    for i, r in enumerate(rows, 2):
        refs = [(r["file"], r["field"])]
        if r["operands"]:
            for op in r["operands"].split(" | "):
                f, _, p = op.partition("#")
                refs.append((f, p))
        try:
            vals = [read_field(root, f, p) for f, p in refs]
            got = compute(r["formula"], vals)
        except (VerifyError, KeyError, IndexError, ValueError, TypeError) as e:
            bad.append("row %d (%s %s %s %s): %s" % (i, r["table"], r["column"], r["instruction"], r["quantity"], e))
            continue
        n += 1
        if got != r["value"]:
            bad.append("row %d (%s %s %s %s draw %s): index %r, re-read %r" % (
                i, r["table"], r["column"], r["instruction"], r["quantity"], r["draw_id"], r["value"], got))
    return n, bad


def main(argv=None):
    import argparse
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    cands = [os.path.dirname(os.path.dirname(here)),
             os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(here))), "experiments")]
    root = next((c for c in cands if os.path.isdir(os.path.join(c, "all8-rerun-2026-12-07", "stage-4", "checks"))),
                cands[0])
    ap.add_argument("--root", default=root)
    a = ap.parse_args(argv)
    with open(a.csv, newline="") as f:
        rows = list(csv.DictReader(f))
    n, bad = verify_rows(rows, a.root)
    for b in bad:
        print("MISMATCH", b)
    print("rows %d, re-read %d, mismatches %d" % (len(rows), n, len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
