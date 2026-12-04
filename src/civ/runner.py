"""Run one isolated Jasper session behind the shared global run gate (ceiling 10).

Usage: PYTHONPATH=src python3 -m civ.runner --script examples/foo/run.tcl --label foo
Outputs one JSON summary to stdout. Raw tool output stays in the unique run directory.
Engine jobs per run: --jobs 1..8 (default 2); launch.tcl applies it and the manifest records it.
Wide-grant experiments may pass --allow-wide-jobs to admit 1..32; the manifest then records the opt-in.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import time
import uuid

from .gate import MAX_SLOTS, RunGate

# Bounded wait for a killed group to leave the process table; a loaded host can take seconds.
DRAIN_SECONDS = 60
# Engine jobs per run: support/civ.tcl civ::limits sets proofgrid max jobs and max local jobs to this value.
# The project default stays 2; up to 8 is accepted for explicit width experiments.
DEFAULT_ENGINE_JOBS = 2
MAX_ENGINE_JOBS = 8
# Explicit opt-in only (run(allow_wide_jobs=True) / --allow-wide-jobs): admit up to this many engine jobs.
MAX_WIDE_ENGINE_JOBS = 32
# Opt-in (run(width_readback=True)): Jasper's own proofgrid caps, read back in launch.tcl after civ::limits and after
# the script, appended to this file in the run directory (never to events.jsonl). A failed query reads "unavailable".
WIDTH_READBACK_FILE = "width-readback.txt"


def width_readback_tcl(at, jobs):
    return ["if {[catch {get_proofgrid_max_jobs} civ_wr_j]} {set civ_wr_j unavailable}",
            "if {[catch {get_proofgrid_max_local_jobs} civ_wr_l]} {set civ_wr_l unavailable}",
            'catch {set civ_wr [open "%s" a]; puts $civ_wr "at=%s requested=%d max_jobs=$civ_wr_j '
            'max_local_jobs=$civ_wr_l"; close $civ_wr}' % (WIDTH_READBACK_FILE, at, jobs)]


def tcl_string(value):
    return '"' + re.sub(r'([\\"$\[\]])', r'\\\1', str(value)).replace('\n', '\\n') + '"'


def find_workspace(script):
    explicit = os.environ.get("CIV_WORKSPACE_ROOT")
    if explicit:
        return Path(explicit).resolve()
    for parent in Path(script).resolve().parents:
        if (parent / "cadencerc").is_file():
            return parent
    raise ValueError("Set CIV_WORKSPACE_ROOT or --workspace-root to the shared server root")


def git_metadata(script):
    def git(*args):
        result = subprocess.run(["git", "-C", str(Path(script).parent), *args],
                                text=True, capture_output=True)
        return result.stdout.strip() if result.returncode == 0 else None
    return {"commit": git("rev-parse", "HEAD"),
            "worktree_status": git("status", "--porcelain")}


def source_fingerprint(script, extra=()):
    """Hash tracked and non-ignored worktree files, including uncommitted fixtures.

    External dependencies must additionally be pinned by the case manifest.
    No environment variables or credential directories are captured.
    """
    script = Path(script).resolve()
    probe = subprocess.run(["git", "-C", str(script.parent), "rev-parse", "--show-toplevel"],
                           text=True, capture_output=True)
    files = {str(script): hashlib.sha256(script.read_bytes()).hexdigest()}
    for known in extra:
        files[str(known)] = hashlib.sha256(Path(known).read_bytes()).hexdigest()
    if probe.returncode == 0:
        root = Path(probe.stdout.strip())
        listing = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--others",
                                  "--exclude-standard", "-z"], capture_output=True, check=True)
        for name in set(listing.stdout.decode().split("\0")) - {""}:
            path = root / name
            if path.is_file():
                files[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def read_events(path):
    if not path.exists():
        return [], []
    events, errors = [], []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError("Event must be an object")
            events.append(event)
        except ValueError as exc:
            errors.append("line %d: %s" % (number, exc))
    return events, errors


def group_running(pgid):
    if Path('/proc/self/stat').exists():
        for entry in Path('/proc').iterdir():
            if not entry.name.isdigit():
                continue
            try:
                data = (entry / 'stat').read_text()
            except (FileNotFoundError, ProcessLookupError):
                continue
            except PermissionError:
                try:
                    owner = entry.stat().st_uid
                except (FileNotFoundError, ProcessLookupError):
                    continue
                if owner == os.getuid():
                    raise RuntimeError('Cannot inspect own process group')
                continue
            fields = data[data.rfind(')') + 2:].split()
            if int(fields[2]) == pgid and fields[0] not in {'Z', 'X'}:
                return True
        return False
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False


def stop_process_group(proc, drain_seconds=DRAIN_SECONDS):
    # Kill descendants even if the launcher exits early. Dedicated session only.
    started = time.monotonic()
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        proc.poll()
        return time.monotonic() - started
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    # Reap the leader and wait until no live (non-zombie) member remains; never release early.
    deadline = time.monotonic() + drain_seconds
    delay = .05
    while proc.poll() is None or group_running(proc.pid):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('Process group has not drained; retaining run slot')
        time.sleep(min(delay, remaining))
        delay = min(delay * 2, 1)
    return time.monotonic() - started


def run(script, label, timeout=120, jobs=DEFAULT_ENGINE_JOBS, workspace_root=None, queue_timeout=300,
        width_readback=False, allow_wide_jobs=False):
    script = Path(script).resolve(strict=True)
    workspace = Path(workspace_root).resolve() if workspace_root else find_workspace(script)
    setup = workspace / "cadencerc"
    if not setup.is_file():
        raise ValueError("Missing course setup: %s" % setup)
    if not isinstance(allow_wide_jobs, bool):
        raise ValueError("allow_wide_jobs must be a bool")
    cap = MAX_WIDE_ENGINE_JOBS if allow_wide_jobs else MAX_ENGINE_JOBS
    if isinstance(jobs, bool) or not isinstance(jobs, int) or not 1 <= jobs <= cap:
        raise ValueError("Engine jobs per run must be an integer 1..%d (default %d)" % (cap, DEFAULT_ENGINE_JOBS))
    if not math.isfinite(timeout) or not math.isfinite(queue_timeout) or timeout <= 0 or queue_timeout < 0:
        raise ValueError("Invalid watchdog/queue timeout")
    safe_label = re.sub(r"[^A-Za-z0-9_.-]", "_", label)[:80]
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + safe_label + "-" + uuid.uuid4().hex[:12]
    out = workspace / "artifacts" / "runs" / run_id
    out.mkdir(parents=True, exist_ok=False)
    support = Path(__file__).resolve().parents[2] / "support" / "civ.tcl"
    wrapper = out / "launch.tcl"
    wrapper.write_text("\n".join([
        "source " + tcl_string(support),
        "set ::civ::engine_jobs %d" % jobs,
        "civ::limits",
    ] + (width_readback_tcl("start", jobs) if width_readback else []) + [
        "if {[catch {source " + tcl_string(script) + "} message options]} {",
        '  puts stderr "CIV_SCRIPT_ERROR $message"',
        '  civ::error_event $message',
        '  exit 1',
        '}',
    ] + (width_readback_tcl("end", jobs) if width_readback else []) + [
        'set done [open "script-completed" w]; puts $done complete; close $done',
        'exit', "",
    ]))
    manifest = {"schema_version": 1, "run_id": run_id, "label": label,
                "hostname": socket.getfqdn(), "script": str(script),
                "script_sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
                "git": git_metadata(script), "engine_jobs": jobs,
                # Configured shared ceiling, not the number of runs actually active.
                "global_run_cap": MAX_SLOTS,
                "watchdog_seconds": timeout, "queue_timeout_seconds": queue_timeout,
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "run_dir": str(out), "setup_script": str(setup)}
    if width_readback:
        manifest["width_readback"] = WIDTH_READBACK_FILE
    if allow_wide_jobs:
        manifest["allow_wide_jobs"] = True
        manifest["max_engine_jobs_admitted"] = MAX_WIDE_ENGINE_JOBS
    initial_sources = source_fingerprint(script, (setup, support))
    (out / "sources.json").write_text(json.dumps(initial_sources, indent=2, sort_keys=True) + "\n")
    manifest["source_fingerprint"] = hashlib.sha256(json.dumps(initial_sources, sort_keys=True).encode()).hexdigest()
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    gate = RunGate(workspace / ".jasper-run-slots", slots=MAX_SLOTS, wait_seconds=queue_timeout)
    started = time.monotonic()
    proc = None
    acquired = False
    launch_attempted = False
    cleanup_verified = True
    outcome = "runner_error"
    returncode = None
    error = None
    drain_seconds = None
    old_handlers = {}
    try:
        for signum in (signal.SIGTERM, signal.SIGHUP):
            old_handlers[signum] = signal.signal(signum, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        gate.acquire(run_id)
        acquired = True
        manifest["queue_seconds"] = time.monotonic() - started
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        command = ["bash", "-lc", 'source "$1" >/dev/null && exec jg -fpv -batch -no_wait -proj "$2" -tcl "$3"',
                   "civ-launch", str(setup), str(out / "jgproject"), str(wrapper)]
        with (out / "console.log").open("w") as log:
            launch_attempted = True
            cleanup_verified = False
            proc = subprocess.Popen(command, cwd=str(out), stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=True)
            try:
                returncode = proc.wait(timeout=timeout)
                terminal_outcome = "completed" if returncode == 0 and (out / "script-completed").exists() else "tool_error"
                drain_seconds = stop_process_group(proc)
                cleanup_verified = True
                outcome = terminal_outcome
            except subprocess.TimeoutExpired:
                outcome = "watchdog_timeout"
    except TimeoutError as exc:
        outcome, error = "queue_timeout", str(exc)
    except KeyboardInterrupt:
        outcome = "interrupted"
    except Exception as exc:
        outcome = "runner_error"
        error = "%s: %s" % (type(exc).__name__, exc)
    finally:
        # A second termination signal must not interrupt cleanup and free a live slot.
        for signum in old_handlers:
            signal.signal(signum, signal.SIG_IGN)
        if proc is not None and not cleanup_verified:
            try:
                drain_seconds = stop_process_group(proc)
                cleanup_verified = True
                returncode = proc.returncode
            except Exception as exc:
                error = (error + '; ' if error else '') + 'Cleanup failed: %s' % exc
                outcome = "cleanup_error"
        if launch_attempted and proc is None:
            error = (error + '; ' if error else '') + 'Process registration uncertain; retaining slot'
            outcome = "cleanup_error"
        if acquired and cleanup_verified:
            try:
                gate.release()
            except Exception as exc:
                error, outcome = "Slot release failed: %s" % exc, "cleanup_error"
        for signum, handler in old_handlers.items():
            signal.signal(signum, handler)
    try:
        events, artifact_errors = read_events(out / "events.jsonl")
    except OSError as exc:
        events, artifact_errors = [], [str(exc)]
    if artifact_errors and outcome == "completed":
        outcome = "artifact_error"
    try:
        sources_changed = source_fingerprint(script, (setup, support)) != initial_sources
    except OSError:
        sources_changed = True
    if sources_changed and outcome == "completed":
        outcome = "source_changed"
    result = {"schema_version": 1, "run_id": run_id, "run_dir": str(out),
              "outcome": outcome, "returncode": returncode, "error": error,
              "elapsed_seconds": time.monotonic() - started, "drain_seconds": drain_seconds,
              "events": events,
              "sources_changed": sources_changed, "artifact_errors": artifact_errors,
              "retained_slot": str(gate.slot) if gate.slot is not None else None}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--script", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--jobs", type=int, default=DEFAULT_ENGINE_JOBS,
                        help="engine jobs per run, 1..%d (default %d)" % (MAX_ENGINE_JOBS, DEFAULT_ENGINE_JOBS))
    parser.add_argument("--allow-wide-jobs", action="store_true",
                        help="explicit opt-in admitting --jobs up to %d for wide-grant experiments" % MAX_WIDE_ENGINE_JOBS)
    parser.add_argument("--queue-timeout", type=float, default=300)
    parser.add_argument("--workspace-root")
    args = parser.parse_args()
    result = run(args.script, args.label, args.timeout, args.jobs, args.workspace_root, args.queue_timeout,
                 allow_wide_jobs=args.allow_wide_jobs)
    print(json.dumps(result))
    return 0 if result["outcome"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
