#!/usr/bin/env python3
"""Stage AP model-call dispatcher (client side). stage-ap/PROTOCOL.md.

  python3 -B stage-ap/dispatch-ap.py --part 1 --dry-run      fetch, verify and stage every request; NO model call
  python3 -B stage-ap/dispatch-ap.py --part 1                MODEL CALLS (26): Part 1, control and R2
  python3 -B stage-ap/dispatch-ap.py --part 2                MODEL CALLS (12): Part 2, R1 and R1 + R2

Before any call (both modes): read requests/index-part<k>.json from the server (written by ap_server.py build), fetch
every request.json, refuse unless its sha256 equals the index, render the prompt locally with the stock client
(stage-ag/client, clean clone of bd91ea3; civ.claude_provider.render_prompt) and refuse unless it equals the server's
rendered prompt sha256; for every control request also refuse unless the local prompt equals the stored round's
prompt.txt sha256 (byte identity with the stock turn). --dry-run stops there and writes
stage-ap/rehearsal-part<k>.json.

Each call is the stock helper turn's client: `python3 -m civ.measured_claude_provider` of stage-ag/client with
--claude $CIV_CLAUDE_BIN --model claude-opus-5-5 --effort high --timeout 300, accounting on
(uninterrupted_automatic, arm M2, purpose generate_helper), a NEW session per call (--session-id uuid4), request on
stdin, normalized response on stdout. At most PARALLEL calls at once. A call with no completed-turn record
(model/completion.json absent: transport, CLI or timeout failure) is repeated once as attempt-2 and listed; a
completed turn whose answer the stock validation refuses is a recorded outcome and is not repeated. Each attempt is
copied to the server under $AP/responses/<rid>/<variant>/attempt-<n>/. Resumable: a call whose last attempt ended
(completed, or failed twice) is never relaunched. When all calls ended, the server's `ap_server.py admit` runs (no
model, no Jasper). Log stage-ap/dispatch-ap-part<k>.log; the last line contains 'dispatcher finished'.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGE = os.path.join(ROOT, "stage-ap")
PEER = os.path.join(ROOT, "stage-ag", "client")
PEER_HEAD = "bd91ea3f5e1bf25a84f1f51ebffb3dd3a3a3230c"
try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
AP = FP + "/artifacts/boundary-rfram-20261201/stage-ap"
HOST = "eda-3"
CLAUDE = os.environ.get("CIV_CLAUDE_BIN") or shutil.which("claude") or "claude"
MODEL, EFFORT, TIMEOUT, GRACE = "claude-opus-5-5", "high", 300.0, 60.0
EXECUTION_CLASS, ARM, PURPOSE = "uninterrupted_automatic", "M2", "generate_helper"
PARALLEL = 2
ENV = dict(os.environ, PATH=os.path.join(ROOT, "stage-z/bin") + ":" + os.environ.get("PATH", ""))
LOCK = threading.Lock()
LOGF = None


def log(m):
    line = time.strftime("%Y-%m-%dT%H:%M:%S%z") + " " + m
    with LOCK:
        if LOGF:
            with open(LOGF, "a") as f:
                f.write(line + "\n")
        print(line, flush=True)


def ssh_bytes(cmd, data=None, timeout=300):
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", HOST, cmd], env=ENV,
                       input=data, capture_output=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError("ssh %r failed rc=%s: %s" % (cmd[:80], p.returncode, p.stderr[-300:]))
    return p.stdout


def sha(b):
    return hashlib.sha256(b).hexdigest()


def render(request_bytes):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from civ import claude_provider as c; "
            "r = c.read_request(sys.stdin.buffer.read()); sys.stdout.buffer.write(c.render_prompt(r))")
    return subprocess.run([sys.executable, "-I", "-c", code, os.path.join(PEER, "src")], input=request_bytes,
                          capture_output=True, check=True).stdout


def stage_requests(part):
    head = subprocess.run(["git", "-C", PEER, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", PEER, "status", "--porcelain"], capture_output=True, text=True).stdout.strip()
    if head != PEER_HEAD or dirty:
        raise SystemExit("refused: the stock client %s is not %s clean" % (PEER, PEER_HEAD))
    index = json.loads(ssh_bytes("cat %s/requests/index-part%d.json" % (AP, part)))
    want = 26 if part == 1 else 12
    if len(index) != want:
        raise SystemExit("refused: index-part%d lists %d requests, expected %d" % (part, len(index), want))
    rows = []
    for m in index:
        d = os.path.join(STAGE, "model", m["rid"], m["variant"])
        os.makedirs(d, exist_ok=True)
        rq = ssh_bytes("cat %s/requests/%s/%s/request.json" % (AP, m["rid"], m["variant"]))
        if sha(rq) != m["request_sha256"]:
            raise SystemExit("refused: %s/%s request sha differs from the index" % (m["rid"], m["variant"]))
        prompt = render(rq)
        if sha(prompt) != m["prompt_sha256"]:
            raise SystemExit("refused: %s/%s local prompt differs from the server render" % (m["rid"], m["variant"]))
        control_ok = None
        if m["variant"] == "control":
            control_ok = sha(prompt) == m["stored_prompt_sha256"] and sha(rq) == m["stored_request_sha256"]
            if not control_ok:
                raise SystemExit("refused: control %s is not byte-identical to the stored turn" % m["rid"])
        for name, data in (("request.json", rq), ("prompt-preview.txt", prompt),
                           ("meta.json", json.dumps(m, indent=1).encode())):
            p = os.path.join(d, name)
            if not os.path.exists(p) or open(p, "rb").read() != data:
                open(p, "wb").write(data)
        rows.append({"rid": m["rid"], "variant": m["variant"], "request_bytes": len(rq), "prompt_bytes": len(prompt),
                     "max_candidates": m["max_candidates"], "vocabulary_allowed": m["vocabulary_allowed"],
                     "control_equals_stored": control_ok, "dir": d})
    return index, rows


def argv_for(m, attempt_dir, session):
    return [sys.executable, "-m", "civ.measured_claude_provider", "--claude", CLAUDE, "--model", MODEL,
            "--effort", EFFORT, "--timeout", "%.3f" % TIMEOUT, "--session-id", session,
            "--artifact-dir", os.path.join(attempt_dir, "model"), "--accounting-dir",
            os.path.join(attempt_dir, "accounting"), "--execution-class", EXECUTION_CLASS,
            "--case-id", m["case_id"], "--arm", ARM, "--purpose", PURPOSE,
            "--group-id", "ap-%s-%s" % (m["rid"], m["variant"]), "--bound-request-sha256", m["request_sha256"],
            "--iteration", str(m["iteration"]), "--target", m["target"]]


def status_of(d):
    p = os.path.join(d, "status.json")
    return json.load(open(p)) if os.path.exists(p) else None


def upload(m, attempt_dir, n):
    dest = "%s/responses/%s/%s/attempt-%d" % (AP, m["rid"], m["variant"], n)
    tar = subprocess.run(["tar", "cf", "-", "-C", attempt_dir, "."], capture_output=True, check=True).stdout
    ssh_bytes("mkdir -p %s && tar xf - -C %s" % (dest, dest), data=tar)


def one_call(m):
    base = os.path.join(STAGE, "model", m["rid"], m["variant"])
    for n in (1, 2):
        d = os.path.join(base, "attempt-%d" % n)
        st = status_of(d)
        if st:
            if n == 1 and st["outcome"] == "infrastructure_failure":
                continue
            return st
        if os.path.exists(d):
            log("SKIP %s/%s attempt-%d: directory exists without status (interrupted dispatcher?); not relaunched"
                % (m["rid"], m["variant"], n))
            return {"outcome": "interrupted"}
        os.makedirs(d)
        session = str(uuid.uuid4())
        env = dict(ENV, PYTHONPATH=os.path.join(PEER, "src"))
        t0, utc0 = time.monotonic(), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        log("call %s/%s attempt-%d session=%s" % (m["rid"], m["variant"], n, session))
        with open(os.path.join(STAGE, "model", m["rid"], m["variant"], "request.json"), "rb") as rin, \
                open(os.path.join(d, "response.json"), "wb") as rout, \
                open(os.path.join(d, "provider.stderr"), "wb") as rerr:
            try:
                rc = subprocess.run(argv_for(m, d, session), stdin=rin, stdout=rout, stderr=rerr, env=env,
                                    timeout=TIMEOUT + GRACE).returncode
            except subprocess.TimeoutExpired:
                rc = "local_hard_timeout"
        completed = os.path.exists(os.path.join(d, "model", "completion.json"))
        outcome = "completed" if rc == 0 else "turn_completed_answer_refused" if completed else \
            "infrastructure_failure"
        st = {"rid": m["rid"], "variant": m["variant"], "attempt": n, "rc": rc, "outcome": outcome,
              "session_id": session, "start_utc": utc0, "end_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "wall_seconds": round(time.monotonic() - t0, 3), "model": MODEL, "effort": EFFORT,
              "timeout_seconds": TIMEOUT, "request_sha256": m["request_sha256"]}
        json.dump(st, open(os.path.join(d, "status.json"), "w"), indent=1)
        try:
            upload(m, d, n)
        except Exception as e:
            log("UPLOAD FAILED %s/%s attempt-%d: %s (local copy kept)" % (m["rid"], m["variant"], n, e))
        log("ended %s/%s attempt-%d rc=%s outcome=%s wall=%.0fs" % (m["rid"], m["variant"], n, rc, outcome,
                                                                       st["wall_seconds"]))
        if outcome != "infrastructure_failure":
            return st
        if n == 1:
            log("REPEAT %s/%s once (infrastructure failure, no completed-turn record)" % (m["rid"], m["variant"]))
    return st


def main(argv=None):
    global LOGF
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", type=int, choices=(1, 2), required=True)
    ap.add_argument("--dry-run", action="store_true", help="stage and verify every request, then stop (no model)")
    a = ap.parse_args(argv)
    if not a.dry_run:
        LOGF = os.path.join(STAGE, "dispatch-ap-part%d.log" % a.part)
        pidf = os.path.join(STAGE, "dispatch-ap-part%d.pid" % a.part)
        if os.path.exists(pidf):
            try:
                os.kill(int(open(pidf).read().split()[0]), 0)
                sys.exit("another part-%d dispatcher is live" % a.part)
            except (OSError, ValueError):
                pass
        open(pidf, "w").write("%d %s\n" % (os.getpid(), time.strftime("%Y-%m-%dT%H:%M:%S%z")))
    index, rows = stage_requests(a.part)
    if a.dry_run:
        out = {"part": a.part, "requests": len(rows), "staged_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "model_calls_made": 0, "client": PEER, "client_head": PEER_HEAD,
               "call_argv_example": argv_for(index[0], "<attempt-dir>", "<new uuid4>"), "rows": rows}
        json.dump(out, open(os.path.join(STAGE, "rehearsal-part%d.json" % a.part), "w"), indent=1)
        for r in rows:
            print("%-14s %-8s request=%7d prompt=%7d cap=%d vocab=%d control_equals_stored=%s"
                  % (r["rid"], r["variant"], r["request_bytes"], r["prompt_bytes"], r["max_candidates"],
                     r["vocabulary_allowed"], r["control_equals_stored"]))
        print("dry run: %d requests staged and verified; stopped before any model call" % len(rows))
        return 0
    log("start part=%d calls=%d parallel=%d" % (a.part, len(index), PARALLEL))
    with ThreadPoolExecutor(PARALLEL) as ex:
        results = list(ex.map(one_call, index))
    failed = [(m["rid"], m["variant"]) for m, r in zip(index, results) if r.get("outcome") != "completed"]
    log("all calls ended; not completed: %s" % failed)
    try:
        out = ssh_bytes("cd / && python3 -I %s/tools/ap_server.py admit" % AP, timeout=600).decode()
        log("server admission: %s" % out.strip()[-300:])
    except Exception as e:
        log("server admission failed: %s (run it by hand)" % e)
    log("dispatcher finished part=%d" % a.part)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
