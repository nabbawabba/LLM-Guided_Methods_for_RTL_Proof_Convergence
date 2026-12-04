"""Pure rules of the fresh-sibling lane (DESIGN.md). stdlib only; no civ, no Jasper, no file access."""
import hashlib

H_ASSERT_PREFIX = "assert -name civ_gh_"                      # the direct-H assert line of proof_script
ASSUMES_EMIT = "civ::emit [dict create event h_assumes assumes [get_property_list -include {type assume}]]"
PREMISE = "civ_sp_"                                           # premise assume names inside H queries only
FORBIDDEN_TEXT = ("$past", "$rose", "$fell", "$stable", "##", "|->", "|=>")   # stay with single-frame facts


def sha(b):
    return hashlib.sha256(b).hexdigest()


def premise_lines(premises):
    return [f"assume -name {p['assume']} {{{p['expression']}}}" for p in premises]


def insert_premises(base, lines, anchor):
    """`base` (bytes) with ONLY `lines` inserted before its unique anchor: the direct-H assert ("assert"), or the
    consumer's assumption-roster emit ("assumes", after the cut, so the roster records them). Refuses otherwise."""
    rows = base.decode().split("\n")
    if rows and rows[-1] == "":
        rows = rows[:-1]
    hits = [i for i, x in enumerate(rows) if (x.startswith(H_ASSERT_PREFIX) if anchor == "assert" else x == ASSUMES_EMIT)]
    if len(hits) != 1:
        raise ValueError(f"anchor {anchor!r} is not unique in the base script ({len(hits)})")
    if any(x.startswith(f"assume -name {PREMISE}") for x in rows):
        raise ValueError("the base already carries premise lines")
    if not lines:
        raise ValueError("no premise line to insert")
    i = hits[0]
    out = rows[:i] + list(lines) + rows[i:]
    if [x for x in out if x not in lines] != rows:
        raise ValueError("render differs from the base by more than the premise lines")
    return ("\n".join(out) + "\n").encode()


def admissibility(row, candidates, boundary_instance, native_scope_ok, expected_assumptions, job):
    """Reasons (empty = admissible) for one certified fact S as a premise of the pending H set.

    row: {candidate_id, kind, expression, identity_expression, referenced, context, direct_script,
          direct_verdict, direct_status}; candidates: {cid: expression} of the pending H.
    """
    why = []
    expr = row.get("expression") or ""
    if row.get("kind") != "direct_global":
        why.append(f"kind {row.get('kind')} is not an independent direct_global certificate")
    if row.get("direct_verdict") != "proved_global" or row.get("direct_status") != ["proven"]:
        why.append("its own direct proof is not natively proven")
    if row.get("identity_expression") != expr:
        why.append("expression differs from the revalidated identity")
    if "assume -name" in (row.get("direct_script") or ""):
        why.append("its direct proof assumed something (possible cycle)")
    if (row.get("direct_script") or "").count("{" + expr + "}") != 1:
        why.append("expression is not exactly once in its direct proof script")
    if row.get("candidate_id") in candidates or expr in candidates.values():
        why.append("it is a pending H itself")
    ctx = row.get("context") or {}
    if ctx.get("init") != "serv.init":
        why.append(f"init {ctx.get('init')!r} is not serv.init")
    if list(ctx.get("assumptions") or []) != list(expected_assumptions):
        why.append("environment assumptions differ from the original 5E")
    if ctx.get("job") != job:
        why.append("certified on another job (mapping)")
    if not native_scope_ok:
        why.append("native goal_scope refused it")
    if any(str(r).startswith(boundary_instance + ".") for r in row.get("referenced") or []):
        why.append("references a name inside the cut instance (cut-private)")
    if any(t in expr for t in FORBIDDEN_TEXT):
        why.append("temporal operator: only single-frame facts are used")
    return why


def place(order, have, cids, max_helpers):
    """Gate order over certified `have` plus the conditionally certified `cids` (final_m2.merge's rule)."""
    for c in cids:
        if c in have:
            raise ValueError(f"{c} is already certified")
        if c not in order:
            raise ValueError(f"{c} is not in the gate order")
    merged = set(have) | set(cids)
    chosen = [c for c in order if c in merged][:max_helpers]
    missing = [c for c in cids if c not in chosen]
    if missing:
        raise ValueError(f"{missing} fall outside the {max_helpers}-helper set in gate order")
    return chosen


def attribution(bh, m2):
    """Common vs M2-only attribution of one H under the same premises and cap (bh/m2: proved / not / None)."""
    if bh is None or m2 is None:
        return "incomplete"
    if bh and m2:
        return "common: both routes proved H under the same certified premises"
    if m2 and not bh:
        return "M2-only: the cut proved H under the premises; the connected direct proof did not"
    if bh and not m2:
        return "BH-only: the connected direct proof proved H under the premises; the cut did not"
    return "neither route proved H under the premises"
