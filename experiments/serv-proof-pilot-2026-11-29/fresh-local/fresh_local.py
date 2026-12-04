#!/usr/bin/env python3
"""Fresh end-to-end BC/M1 cell: learning (frozen loop) + one connected original-P solve, one 900 s clock.

    python3 -B fresh_local.py preflight --host eda-1 --case add --arm M1 --cell fresh-m1-add
    python3 -B fresh_local.py run       --host eda-1 --case add --arm M1 --cell fresh-m1-add

Local, on the client. Nothing here edits a frozen or primary file; the learning phase is the unchanged
external matched launcher (`matched-serv-2026-11-29/m1/launch_cell.py`, imported, not copied), and the
final solve is the plan-tested `serv-proof-pilot-2026-11-29/local/final_solve.py`, staged read-only on
the server.

  t0       the guard's monotonic entry of the first controller step (first native solve); this
           process shares that clock (same machine). Everything until the final solve returns counts.
  learn    launch_cell.run with --budget-seconds LEARN (default 540): fresh session, 2 C x 3, hold+capture,
           M1 one H batch; no step or turn starts after t0+LEARN, a dispatched step drains. The launcher's
           own audit and drain probe run after it (counted).
  drain    the final is dispatched only once the learning cell is drained (no live process, no unfinished
           native run of the cell); re-probed every DRAIN_POLL s while a final is still possible.
  final    L = min(FINAL_MAX, floor(TOTAL - elapsed - RESERVE)); skipped if L < FINAL_MIN. One ssh call to
           final_solve.py run: it re-derives every C (gate-bound provider + structural transfer) and every
           local H (load_local lifting) from the cell itself and assumes exactly those; empty -> plain.
  no final both targets already credited in learning, a covered connected replay, no first dispatch,
           preparation refusal, an undrained cell, or L < FINAL_MIN. Each is recorded.
  credit   a target counts if a validated proof returned by t0+TOTAL: learning (launcher audit of the
           frozen revalidate_consumer) or final (final_solve `completed`, outcome proved*). Later proofs
           are kept and labelled, never credited.

Every outcome, including ssh/transport/launcher failures, is written to fresh-local/cells/<cell>/fresh.json
(exclusive). A cell is never rerun or resumed: existing outputs refuse.
"""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import socket
import sys
import time
from datetime import datetime, timezone
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
PILOT = HERE.parent                                            # serv-proof-pilot-2026-11-29
PROJECT = PILOT.parent
LAUNCHER = PROJECT / "matched-serv-2026-11-29" / "m1"
LOCAL_FINAL = PILOT / "local" / "final_solve.py"
CELLS = HERE / "cells"
LANES = HERE / "lanes"

try:
    WORKSPACE = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    WORKSPACE = ""
if not WORKSPACE.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
TOOL = WORKSPACE + "/artifacts/serv-proof-pilot-20261129/tools/fresh-local/final_solve.py"
FINAL_AREA = "artifacts/serv-proof-pilot-20261129/fresh-local"
TOTAL, LEARN, FINAL_MAX, FINAL_MIN = 900.0, 540.0, 300, 30
RESERVE = 25.0               # validation (~1-4 s) + runner/Jasper setup (~6-7 s) + ssh, measured in local/ runs
DRAIN_POLL = 10.0
CASES = ("add", "xori", "srai", "bge", "jalr", "sw")
ORDER_MESSAGE = "consumer was run under another certified or local-helper set"


class Refused(RuntimeError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_new(path, data):
    with open(path, "x") as handle:
        handle.write(json.dumps(data, indent=2, sort_keys=True, default=str) + "\n")


def load_launcher(repository=None, commit=None, peer=None):
    """The unchanged matched launcher; only its module constants may point at another pinned source."""
    sys.path.insert(0, str(LAUNCHER))
    import launch_cell as lc
    if commit:
        lc.COMMIT = commit
    if peer:
        lc.PEER = Path(peer).resolve()
    if repository:
        lc.REPOSITORY = repository
    return lc


# --- pure decisions (unit-tested) -------------------------------------------------------------------

def final_limit(elapsed, total=TOTAL, cap=FINAL_MAX, reserve=RESERVE, minimum=FINAL_MIN):
    """The final prove limit, or None when less than `minimum` seconds would remain."""
    left = math.floor(total - elapsed - reserve)
    return min(cap, left) if left >= minimum else None


def route_state(result, guard_rows, stderr_of):
    """(route_complete, note) from the launcher result and guard rows; status-order refusals named."""
    outcome = str(result.get("unattended_outcome"))
    steps = [r for r in guard_rows if r.get("event") == "step_end"]
    last = steps[-1] if steps else {}
    if outcome.startswith("finished:") or last.get("status") == "finished":
        if outcome.startswith("finished:"):
            return True, None
        stop = result.get("unattended_stop") or {}
        if stop.get("reason") == "remote_status_failed" and ORDER_MESSAGE in stderr_of(stop.get("journal")):
            return True, "post_terminal_status_order_refusal"
        return True, f"terminal step finished; coordinator ended {outcome}"
    if outcome == "stopped:wall_cutoff":
        return True, "learning_cutoff"
    stop = result.get("unattended_stop") or {}
    if stop.get("reason") == "remote_status_failed" and ORDER_MESSAGE in stderr_of(stop.get("journal")):
        return False, "route_truncated_status_order"
    return False, f"learning ended {outcome}"


def decide_final(result, t0, drained, learned):
    """None to launch the final, else the recorded reason for not launching it."""
    if result.get("stage") != "unattended" or t0 is None:
        return "no_first_dispatch" if result.get("stage") == "unattended" else f"learning_{result.get('outcome')}"
    if result.get("loop_outcome") == "original_violation_witness":
        return "original_violation_in_learning"
    if all(learned[t]["credited"] for t in ("rd", "pc")):
        return "natural_completion_learning"
    if not drained:
        return "learning_cell_not_drained"
    return None


def learned_credit(result, total=TOTAL):
    out = {}
    for t in ("rd", "pc"):
        row = (result.get("targets") or {}).get(t) or {}
        offset = row.get("offset_seconds")
        proved = bool(row.get("proved")) and row.get("validated") is True
        out[t] = {"proved": proved, "offset_seconds": offset,
                  "credited": proved and isinstance(offset, (int, float)) and offset <= total,
                  "consumer_phase": row.get("consumer_phase"), "launcher_status": row.get("status")}
    return out


def credit(learned, final, final_end_offset, total=TOTAL):
    """First validated proof per target returned by t0+total; later or unvalidated proofs labelled."""
    out = {}
    completed = (final or {}).get("status") == "completed"
    for t in ("rd", "pc"):
        if learned[t]["credited"]:
            out[t] = {"credited": True, "stage": "learning", "offset_seconds": learned[t]["offset_seconds"]}
            continue
        row = ((final or {}).get("targets") or {}).get(t) or {}
        proved = completed and str(row.get("outcome", "")).startswith("proved")
        if proved and final_end_offset is not None and final_end_offset <= total:
            out[t] = {"credited": True, "stage": "final", "offset_seconds": final_end_offset,
                      "native_property_seconds": row.get("time"), "outcome": row.get("outcome")}
        elif proved:
            out[t] = {"credited": False, "stage": "final", "label": "proved_after_deadline",
                      "offset_seconds": final_end_offset, "outcome": row.get("outcome")}
        else:
            out[t] = {"credited": False, "stage": "final" if final else "learning",
                      "label": row.get("outcome") or ("no_final" if final is None else "final_not_completed")}
    out["full_case_credited"] = out["rd"]["credited"] and out["pc"]["credited"]
    return out


def final_command(ws, repository, commit, cell, seconds, tool=TOOL, area=FINAL_AREA):
    rel = os.path.relpath(repository, ws)
    q = shlex.quote
    return (f"cd {q(repository)} && source {q(ws + '/cadencerc')} >/dev/null 2>&1 && PYTHONPATH=.:src "
            f"python3 -B {q(tool)} run {q(ws)} {q(cell)} --seconds {int(seconds)} --out-area {q(area)} "
            f"--worktree {q(rel)} --commit {q(commit)}")


def classify_final(span, stdout):
    """(report or None, label): completed / refused (final_solve's own refusal) / infrastructure."""
    try:
        report = json.loads(stdout)
    except ValueError:
        report = None
    if span.get("timed_out"):
        return report, "final_transport_uncertain"
    if not isinstance(report, dict):
        return None, f"final_infrastructure_failure_exit_{span.get('returncode')}"
    if span.get("returncode") == 0 and report.get("status") == "completed":
        return report, "final_completed"
    if span.get("returncode") == 2 and report.get("status") == "refused":
        return report, "final_refused_" + str((report.get("refusal") or {}).get("where"))
    return report, f"final_infrastructure_failure_exit_{span.get('returncode')}"


# --- driver -----------------------------------------------------------------------------------------

class Driver:
    def __init__(self, a, lc, clock=time.monotonic, sleep=time.sleep):
        self.a, self.lc, self.clock, self.sleep = a, lc, clock, sleep
        self.cell_dir = CELLS / a.cell
        self.record = {"kind": "fresh_local_cell", "cell": a.cell, "host": a.host, "case": a.case_id, "arm": a.arm,
                       "policy": {"total_seconds": a.total, "learning_seconds": a.learn, "final_max_seconds": a.final_max,
                                  "final_min_seconds": FINAL_MIN, "reserve_seconds": a.reserve,
                                  "engine_jobs_per_call": 2, "clock": "local time.monotonic, t0 = guard first step"},
                       "source": {"repository": a.repository, "commit": a.commit, "peer": str(lc.PEER),
                                  "final_tool": a.tool, "final_tool_sha256": sha256(LOCAL_FINAL),
                                  "driver_sha256": sha256(__file__)},
                       "created_utc": now(), "events": []}

    def note(self, event, **fields):
        self.record["events"].append(dict(event=event, monotonic=self.clock(), utc=now(), **fields))

    def launcher_args(self):
        a = self.a
        return SimpleNamespace(cell=a.cell, workspace=a.workspace, repository=a.repository, host=a.host,
                               case=a.case_id, arm=a.arm, budget_seconds=a.learn, lane=a.lane,
                               boundary="alu", claude=a.claude, execution_class=a.execution_class)

    def checks(self, server):
        """Before t0 (uncharged): no outputs, staged final tool identical to local/final_solve.py."""
        problems = []
        if self.cell_dir.exists():
            problems.append(f"{self.cell_dir} exists: outputs already produced, never rerun")
        span, out, err = server.ssh(f"sha256sum {shlex.quote(self.a.tool)} && ls -d "
                                    f"{shlex.quote(self.a.workspace + '/' + FINAL_AREA + '/' + self.a.cell)}-* "
                                    "2>/dev/null; true", 120, "final_tool")
        if span["returncode"] != 0 or not out.split() or out.split()[0] != sha256(LOCAL_FINAL):
            problems.append(f"staged final tool {self.a.tool} differs from {LOCAL_FINAL} or is missing")
        if len(out.split()) > 2:
            problems.append(f"a final output for {self.a.cell} already exists on the server: {out.split()[2:]}")
        report, more = self.lc.preflight(self.launcher_args(), record=False)
        return problems + more, report

    def drained(self, result):
        if (result.get("drain") or {}).get("drained"):
            return True
        deadline_for_final = self.t0 + self.a.total - self.a.reserve - FINAL_MIN
        while self.clock() < deadline_for_final:
            self.sleep(DRAIN_POLL)
            try:
                status = self.lc.drain(SimpleNamespace(cell=self.a.cell, workspace=self.a.workspace,
                                                       repository=self.a.repository, confirm_local_child_exited=True))
            except Exception as exc:                         # retained, not fatal
                self.note("drain_probe_failed", error=f"{type(exc).__name__}: {exc}")
                continue
            self.note("drain_probe", drained=status.get("drained"), live=len(status.get("live_processes") or []),
                      unfinished=len(status.get("unfinished_runs") or []))
            if status.get("drained"):
                return True
        return False

    def run(self):
        a, lc = self.a, self.lc
        server = lc.Server(a.host, a.workspace, a.repository)
        problems, pre = self.checks(server)
        if problems:
            raise Refused("; ".join(problems))
        lane = lane_claim(a.host, a.cell)
        try:
            self.cell_dir.mkdir(parents=True)
        except OSError:
            lane.unlink()                                    # our own fresh claim; nothing ran
            raise Refused(f"{self.cell_dir} could not be created exclusively") from None
        self.record["preflight"] = {"launcher": pre.get("server"), "problems": []}
        self.t0 = None
        try:
            self.note("learning_start")
            try:
                result = lc.run(self.launcher_args())
            except lc.Refused as exc:
                result = {"stage": "launcher", "outcome": f"launcher_refused: {exc}"}
            except KeyboardInterrupt:
                self.record["outcome"] = "driver_interrupted_during_learning"
                raise
            except Exception as exc:                         # infrastructure: retained, no final
                result = {"stage": "launcher", "outcome": f"launcher_error: {type(exc).__name__}: {exc}"}
            self.note("learning_end", outcome=result.get("outcome"))
            guard = lc.read_guard(lc.RUNS / a.cell / lc.GUARD_FILE)
            self.t0 = next((r["monotonic"] for r in guard if r.get("event") == "t0"), None)
            learned = learned_credit(result, a.total)
            complete, route_note = route_state(result, guard, self.stderr_of)
            self.record["learning"] = {
                "launcher_cell": str(lc.RUNS / a.cell), "outcome": result.get("outcome"),
                "unattended_outcome": result.get("unattended_outcome"), "loop_outcome": result.get("loop_outcome"),
                "route_complete": complete, "route_note": route_note, "targets": learned,
                "cutoff": result.get("cutoff"), "drain": result.get("drain"),
                "end_offset": (result.get("timing") or {}).get("end_offset"),
                "returned_offset": None if self.t0 is None else self.clock() - self.t0}
            reason = decide_final(result, self.t0, True, learned)
            if reason is None:
                reason = None if self.drained(result) else "learning_cell_not_drained"
            final, end_offset = None, None
            if reason is None:
                elapsed = self.clock() - self.t0
                seconds = final_limit(elapsed, a.total, a.final_max, a.reserve)
                if seconds is None:
                    reason = "final_budget_exhausted"
                    self.record["final_budget"] = {"elapsed_before_final": elapsed}
            if reason is None:
                final, end_offset = self.final(server, seconds, elapsed)
            else:
                self.record["final"] = {"launched": False, "reason": reason}
            self.record["credit"] = credit(learned, final, end_offset, a.total)
        except KeyboardInterrupt:
            self.record.setdefault("outcome", "driver_interrupted")
            raise
        except Exception as exc:
            self.record["outcome"] = f"driver_error: {type(exc).__name__}: {exc}"
        finally:
            self.record.setdefault("outcome", "completed")
            released = self.release(server, lane)
            self.record["lane_released"] = released
            self.record["finished_utc"] = now()
            write_new(self.cell_dir / "fresh.json", self.record)
        return self.record

    def final(self, server, seconds, elapsed):
        a = self.a
        logs = self.cell_dir / "final-ssh"
        logs.mkdir()
        server.log_dir = logs
        command = final_command(a.workspace, a.repository, a.commit, a.cell, seconds, a.tool)
        timeout = seconds + 120 + 300 + 180                  # watchdog + queue timeout + validation slack
        dispatch = self.clock() - self.t0
        self.note("final_dispatch", seconds=seconds, offset=dispatch)
        span, out, err = server.ssh(command, timeout, "final")
        end_offset = self.clock() - self.t0
        report, label = classify_final(span, out)
        self.record["final"] = {"launched": True, "label": label, "prove_limit_seconds": seconds,
                                "elapsed_before_final": elapsed, "dispatch_offset": dispatch,
                                "end_offset": end_offset, "ssh": span, "stderr_tail": err[-2000:],
                                "out_dir": f"{a.workspace}/{FINAL_AREA}/{a.cell}-{seconds}s",
                                "report": report}
        return report, end_offset

    def release(self, server, lane):
        """The host lane is released only after the final's native run (if any) has drained."""
        final = self.record.get("final") or {}
        if str(self.record.get("outcome")).startswith("driver_interrupted"):
            return False                                     # the learning flow may still run: keep the lane
        if not final.get("launched"):
            os.replace(lane, self.cell_dir / "lane-released.json")
            return True
        try:
            server.log_dir = None
            status = self.lc.drain_check(server, final["out_dir"], self.cell_dir, True)
        except Exception as exc:
            self.record["final_drain"] = {"drained": False, "error": f"{type(exc).__name__}: {exc}"}
            return False
        self.record["final_drain"] = status
        if status.get("drained") and not final["label"].endswith("transport_uncertain"):
            os.replace(lane, self.cell_dir / "lane-released.json")
            return True
        return False

    def stderr_of(self, journal):
        try:
            return Path(f"{journal}.stderr").read_text() if journal else ""
        except OSError:
            return ""


def lane_claim(host, cell):
    LANES.mkdir(parents=True, exist_ok=True)
    path = LANES / f"{host}.lock"
    try:
        write_new(path, {"cell": cell, "claimed_utc": now(), "local_host": socket.getfqdn(), "pid": os.getpid()})
    except FileExistsError:
        raise Refused(f"fresh lane {host} is held by {json.loads(path.read_text())}; drain that cell first") from None
    return path


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("action", choices=("preflight", "run"))
    p.add_argument("--host", required=True)
    p.add_argument("--case", required=True, choices=CASES)
    p.add_argument("--arm", required=True, choices=("BC", "M1"))
    p.add_argument("--cell", required=True, help="fresh id, e.g. fresh-m1-add (never reused)")
    p.add_argument("--workspace", default=WORKSPACE)
    p.add_argument("--repository", help="server worktree (default: the launcher's caa0b0d worktree)")
    p.add_argument("--commit", help="required HEAD prefix of --repository (default: the launcher's)")
    p.add_argument("--peer", help="local peer of --repository (default: the launcher's)")
    p.add_argument("--tool", default=TOOL, help="staged read-only copy of local/final_solve.py")
    p.add_argument("--total", type=float, default=TOTAL)
    p.add_argument("--learn", type=float, default=LEARN)
    p.add_argument("--final-max", type=int, default=FINAL_MAX)
    p.add_argument("--reserve", type=float, default=RESERVE)
    p.add_argument("--lane", help="launcher lane (default: the host)")
    p.add_argument("--claude")
    p.add_argument("--execution-class", default="development_control")
    a = p.parse_args(argv)
    if not re.fullmatch(r"fresh(rep)?-(bc|m1)-[a-z0-9_.-]+", a.cell) or a.arm.lower() not in a.cell:
        p.error("--cell must be a new fresh-<bc|m1>-<case>[...] id matching --arm")
    if not 0 < a.learn < a.total or not FINAL_MIN <= a.final_max <= 3600:
        p.error("need 0 < --learn < --total and a sane --final-max")
    lc = load_launcher(a.repository, a.commit, a.peer)
    a.repository, a.commit = a.repository or lc.REPOSITORY, a.commit or lc.COMMIT
    a.case_id = f"serv_insn_{a.case}"
    driver = Driver(a, lc)
    try:
        if a.action == "preflight":
            problems, report = driver.checks(lc.Server(a.host, a.workspace, a.repository))
            print(json.dumps({"problems": problems, "launcher": report}, indent=2, sort_keys=True, default=str))
            return 0 if not problems else 1
        record = driver.run()
    except (Refused, lc.Refused) as exc:
        print(f"fresh cell refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({k: record.get(k) for k in ("cell", "outcome", "learning", "final", "credit", "lane_released")},
                     indent=2, sort_keys=True, default=str))
    return 0 if record["outcome"] == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
