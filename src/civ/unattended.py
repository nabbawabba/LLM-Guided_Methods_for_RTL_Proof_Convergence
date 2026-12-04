"""Unattended request/resume for ONE prepared SERV BC loop (one case). Plumbing only.

One local process per prepared case drives the server-authoritative
`civ.serv_bc_loop` over an existing EDA SSH alias, strictly serially:

  status (read-only) -> step (native phases, server side) -> awaiting_response
  -> read the exact request -> one measured, tool-free Claude turn
  (`civ.measured_claude_provider`, unchanged) -> verify the provider's own
  artifacts -> stage them on the server, readback -> step --response
  --artifacts (the bridge binds the staged artifacts at admission) -> ...

With `--arm M1` (opt-in; BC is the default and unchanged) the same coordinator carries the
contract and helper requests of ONE M1 loop in one case session: each kind has its own fixed
request path, task, purpose, reservation name and cap (the loop's contract rounds and its one
helper batch), and a helper response carries the declared model/effort/session it was verified
against. The controller alone chooses C or H.

The loop proves, admits and bounds everything; this module only carries bytes.
It never retries: a failed or unverifiable model turn, an uncertain remote step
and any identity or binding difference stop the case for the operator.

Durable local state lives in one case directory: `case.json` (the bound
configuration, session and source identities), `turns/<round>-<hash>/` (one
exclusive reservation per paid turn, the provider artifacts and the launch
result), `segments/<n>/` (one per invocation: SSH journal, step records,
summary) and `accounting/` (the existing recorder). `inflight.json` exists
exactly while a mutating step may be running; after a crash or SSH failure it
stays until `reconcile`, which the operator runs only after confirming that no
remote step of this case is still alive. The server lease is
`<loop>/unattended/owner.json`; nothing removes it. Manual bypass of the lease
is an operating restriction, not something this module can prevent.
"""

import argparse
import base64
import contextlib
import fcntl
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import socket
import stat
import subprocess
import sys
import time
import uuid

from . import accounting, claude_provider, generation
from .generation import CONTRACT_CANDIDATES, HELPER_CANDIDATES, digest
from .measured_claude_provider import RESPONSE_FILE
from .model_evidence import PLAIN_FILES, RECORD_FILES, read_turn_evidence
from .remote import SSHWorkspace, within

SCHEMA = 1
ARM = "BC"
M1 = "M1"
TARGETS = ("rd", "pc")
PURPOSE = "generate_contract"
ORIGIN = "claude-cli:{model}"
STATUSES = ("awaiting_response", "finished", "stopped", "next")
SHA = re.compile(r"[0-9a-f]{64}")
# A contract turn keeps the BC name; an M1 helper turn has its own, so the two kinds never share
# a reservation even in the same controller round.
TURN = re.compile(r"(round|helper)-([1-9][0-9]?)-([0-9a-f]{16})")
KINDS = {
    "contract": {"task": CONTRACT_CANDIDATES, "purpose": PURPOSE, "turn": "round", "request": "round-{r}.json",
                 "who": "driver"},
    "helper": {"task": HELPER_CANDIDATES, "purpose": "generate_helper", "turn": "helper",
               "request": "round-{r}-helper.json", "who": "target"},
}
# Paid-turn ceilings: the loop's highest C budget (serv_bc_loop.MAX_C_ROUNDS, 10 for BC) and, for M1, its
# own C ceiling (serv_bc_loop.M1_MAX_C_ROUNDS, 4) plus its one helper batch. A case's own --max-turns must also
# fit the loop's actual caps (`turn_caps`), so a default 2-round loop still allows at most 2 (BC) or 3 (M1) turns.
BC_MAX_TURNS = 10
M1_MAX_C_TURNS = 4
M1_MAX_TURNS = M1_MAX_C_TURNS + 1   # never an extra contract turn because of the helper batch
# Only with the explicit `--residual-turn` (an M1 loop initialized with `--residual-depth`): one more helper turn,
# so 4 C + ordinary H + residual H fits; absent, every bound, message and persisted case is unchanged.
M1_RESIDUAL_MAX_TURNS = M1_MAX_TURNS + 1
RESIDUAL_TURN = "residual_turn"
UPLOAD = tuple(RECORD_FILES) + tuple(PLAIN_FILES)  # exactly the provider's own files
MAX_UPLOAD_BYTES = 8 << 20
MAX_ITERATIONS = 24
PROVIDER_GRACE_SECONDS = 60
BOUND = ("host", "workspace", "repository", "loop", "case_id", "model", "effort", "claude",
         "model_timeout", "ssh_timeout", "max_turns", "execution_class")
LOCAL_SOURCES = ("unattended.py", "remote.py", "measured_claude_provider.py", "claude_provider.py",
                 "model_evidence.py", "accounting.py", "generation.py")
REMOTE_SOURCES = ("unattended.py", "serv_bc_loop.py", "serv_hierarchy.py", "serv_hierarchy_native.py",
                  "serv_hierarchy_request.py", "blocking.py", "generation.py", "runner.py", "gate.py")
# M1 also pins every module its consumer SST/helper request/gate/proof path imports.
M1_REMOTE_SOURCES = REMOTE_SOURCES + (
    "serv_cti.py", "serv_global.py", "serv_helper_request.py", "serv_helper.py", "serv_guards.py",
    "claude_provider.py", "model_evidence.py", "helper_flow.py", "helper_feedback.py", "experiments.py",
    "accounting.py", "contract_candidates.py", "contract_flow.py", "contracts.py", "structural_transfer.py",
    "facts.py")
# The server builds the request (and binds the helper prompt digest) with these; the local provider
# renders the prompt and validates the response with them. M1 requires both sides to be identical.
M1_SHARED_SOURCES = ("claude_provider.py", "generation.py")
SERVER_OPS = ("fingerprint", "loop", "claim", "request", "stage", "digests")
CD = 'cd "$1" || exit 97; shift; exec "$@"'
SRC_ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = ("import sys; sys.path.insert(0, sys.argv.pop(1)); "
             "from civ.measured_claude_provider import main; raise SystemExit(main())")
SCOPE_FRESH = ("prepared-loop execution from an initialized empty BC loop; job preparation, loop init, "
               "local configuration, source checks and the ownership claim are excluded")
SCOPE_CONTINUATION = ("prepared-loop continuation after earlier work or a resume; not full-case latency, "
                      "and earlier segments are never added to it")
NESTING = ("The envelope encloses everything else in this segment. Each SSH `step` span encloses the "
           "native phases that step launched (each native span includes its gate queue wait). SSH "
           "status/read/stage spans enclose only remote Python. A turn's local provider-process span "
           "encloses its accounting wrapper span and lies outside every SSH span. Nothing here is "
           "derived by subtraction and native spans are never added to SSH spans.")
PAUSE_NOTE = "The controller's request-to-response interval; includes model and transport, not service time."


class Refused(ValueError):
    pass


class RemoteFailed(RuntimeError):
    def __init__(self, message, journal=None):
        super().__init__(message)
        self.journal = journal


class RemoteUncertain(RemoteFailed):
    """The remote command may have run, partly or fully."""


class Stop(Exception):
    def __init__(self, reason, **details):
        super().__init__(reason)
        self.reason, self.details = reason, details


def now():
    return accounting.utc_now()


def write_new(path, data):
    with Path(path).open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def write_json_new(path, value):
    write_new(path, accounting.json_bytes(value))


def read_json(path):
    return json.loads(Path(path).read_bytes())


def optional_json(path):
    try:
        return read_json(path)
    except (OSError, ValueError):
        return None


def file_sources(root, names):
    return {name: accounting.file_digest(Path(root) / name) for name in names}


# --- server side (runs from the pinned repository through `_server`) -----------

def read_nofollow(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Refused(f"{path} is not a regular file")
        return stream.read()


def create_nofollow(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def real_dir(path, create=False):
    if create:
        with contextlib.suppress(FileExistsError):
            os.mkdir(path, 0o700)
    if not stat.S_ISDIR(os.lstat(path).st_mode):
        raise Refused(f"{path} is not a real directory")
    return Path(path)


def place(path, data):
    """Create exclusively, or accept an existing file only with identical bytes."""
    try:
        create_nofollow(path, data)
    except FileExistsError:
        if digest(read_nofollow(path)) != digest(data):
            raise Refused(f"Staged file {path.name} differs from this turn's bytes") from None


def server_loop(workspace, loop):
    artifacts = os.path.join(os.path.realpath(workspace), "artifacts")
    real = os.path.realpath(loop)
    if os.path.commonpath([artifacts, real]) != artifacts or real == artifacts:
        raise Refused("The loop is outside workspace/artifacts")
    return real_dir(real)


def turn_digests(turn):
    provider = real_dir(turn / "provider")
    files = {}
    for name in sorted(os.listdir(provider)):
        if name not in UPLOAD:
            raise Refused(f"Unexpected staged file {name}")
        files[name] = digest(read_nofollow(provider / name))
    manifest = turn / "manifest.json"
    return {"files": files,
            "manifest_sha256": digest(read_nofollow(manifest)) if os.path.lexists(manifest) else None}


def server_op(op, workspace, loop, round_=None, turn=None, payload=b"", kind=None, arm=None):
    """One fixed server operation; returns the bytes printed on stdout."""
    loop = server_loop(workspace, loop)
    base = loop / "unattended"
    if op == "fingerprint":
        here = Path(__file__).resolve()
        sources = file_sources(here.parent, M1_REMOTE_SOURCES if arm == M1 else REMOTE_SOURCES)
        sources["support/civ.tcl"] = accounting.file_digest(here.parents[2] / "support" / "civ.tcl")
        return accounting.json_bytes(sources)
    if op == "loop":
        data = json.loads(read_nofollow(loop / "loop.json"))
        if data.get("loop") != "serv_bc_loop":
            raise Refused("Not a SERV BC loop directory")
        info = {
            "job": data.get("job"), "case_id": data.get("case_id"), "boundary": data.get("boundary"),
            "policy": data.get("policy"), "created_utc": data.get("created_utc"),
            "rounds": len(data.get("rounds") or []), "log": len(data.get("log") or []),
            "owned": os.path.lexists(base)}
        if "m1" in data:   # an M1 loop only; a BC loop's bytes are unchanged
            info["m1"] = data["m1"]
        return accounting.json_bytes(info)
    if op == "claim":
        owner = json.loads(payload)
        if not isinstance(owner, dict) or not isinstance(owner.get("case_run_id"), str):
            raise Refused("Malformed owner record")
        try:
            os.mkdir(base, 0o700)
            claimed = True
        except FileExistsError:
            claimed = False
        real_dir(base)
        if claimed:
            create_nofollow(base / "owner.json", accounting.json_bytes(owner))
            real_dir(base / "turns", create=True)
        return accounting.json_bytes({"claimed": claimed, "owner": json.loads(read_nofollow(base / "owner.json"))})
    if op == "request":
        if not isinstance(round_, int) or not 1 <= round_ <= 99:
            raise Refused("Round out of range")
        if kind not in (None, *KINDS):
            raise Refused(f"Unknown request kind {kind!r}")
        return read_nofollow(loop / "requests" / KINDS[kind or "contract"]["request"].format(r=round_))
    if op not in ("stage", "digests") or not isinstance(turn, str) or not TURN.fullmatch(turn):
        raise Refused("Unknown server operation or turn")
    turn_dir = real_dir(base / "turns") / turn
    if op == "digests":
        return accounting.json_bytes(turn_digests(real_dir(turn_dir)))
    record = json.loads(payload)
    manifest, files = record["manifest"], record["files"]
    owner = json.loads(read_nofollow(base / "owner.json"))
    if manifest.get("case_run_id") != owner.get("case_run_id") or manifest.get("turn") != turn:
        raise Refused("This turn does not belong to the loop's owner")
    decoded = {name: base64.b64decode(files[name], validate=True) for name in sorted(files)}
    if set(decoded) - set(UPLOAD) or {n: digest(d) for n, d in decoded.items()} != manifest.get("files"):
        raise Refused("Staged files differ from their manifest")
    provider = real_dir(real_dir(turn_dir, create=True) / "provider", create=True)
    for name, data in decoded.items():
        place(provider / name, data)
    place(turn_dir / "manifest.json", accounting.json_bytes(manifest))  # last
    return accounting.json_bytes(turn_digests(turn_dir))


def server_main(argv):
    parser = argparse.ArgumentParser(prog="civ.unattended _server")
    parser.add_argument("op", choices=SERVER_OPS)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--loop", required=True)
    parser.add_argument("--round", type=int)
    parser.add_argument("--turn")
    parser.add_argument("--kind", choices=tuple(KINDS))
    parser.add_argument("--arm", choices=(M1,))
    args = parser.parse_args(argv)
    try:
        payload = sys.stdin.buffer.read() if args.op in ("claim", "stage") else b""
        out = server_op(args.op, args.workspace, args.loop, args.round, args.turn, payload, args.kind, args.arm)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"unattended server {args.op} refused: {exc}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(out)
    return 0


# --- transport -------------------------------------------------------------------

class Remote(SSHWorkspace):
    """Fixed commands only, run from the pinned repository with an explicit workspace.

    The runner sources `<workspace>/cadencerc` itself for every Jasper launch; the
    remote Python needs only the repository's `src`, the workspace root and the
    repository as working directory. Every call keeps its command, stdout, stderr
    and measured span in this segment's own journal, including failures.
    """

    SSH = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10")

    def __init__(self, host, workspace, repository, loop, journal, timeout):
        super().__init__(host, workspace, repository, journal, timeout)
        self.artifacts = self.workspace / "artifacts"
        self.loop = within(loop, self.artifacts)
        if self.loop == self.artifacts:
            raise Refused("The loop must be a directory below workspace/artifacts")
        self.spans = []

    def python(self, module, *args):
        return ["sh", "-c", CD, "civ-unattended", str(self.repository), "env",
                f"PYTHONPATH={self.repository / 'src'}", f"CIV_WORKSPACE_ROOT={self.workspace}",
                "python3", "-B", "-m", module, *args]

    def call(self, argv, payload=None, accepted_codes=(0,), op="ssh"):
        self.sequence += 1
        stem = self.journal / f"ssh-{self.sequence:03d}-{op}"
        command = [*self.SSH, self.host, shlex.join(argv)]
        write_new(f"{stem}.command.json", (json.dumps(command) + "\n").encode())
        code, timed_out, started = None, False, time.monotonic()
        with open(f"{stem}.stdout", "xb") as out, open(f"{stem}.stderr", "xb") as err:
            try:
                code = subprocess.run(command, input=payload or b"", stdout=out, stderr=err,
                                      timeout=self.timeout, check=False).returncode
            except subprocess.TimeoutExpired:
                timed_out = True
        span = {"op": op, "seconds": time.monotonic() - started, "returncode": code,
                "timed_out": timed_out, "journal": str(stem)}
        self.spans.append(span)
        write_json_new(f"{stem}.result.json", span)
        if timed_out:
            raise RemoteUncertain(f"SSH {op} timed out after {self.timeout}s; remote completion unknown", str(stem))
        if code not in accepted_codes:
            raise RemoteFailed(f"SSH {op} exited {code}; see {stem}.stderr", str(stem))
        return Path(f"{stem}.stdout").read_bytes()

    def controller(self, action, *extra):
        if action not in ("status", "step"):
            raise Refused("Only serv_bc_loop status and step are allowed")
        out = self.call(self.python("civ.serv_bc_loop", action, "--loop", str(self.loop),
                                    "--workspace-root", str(self.workspace), *extra), op=action)
        return json.loads(out)

    def server(self, op, round_=None, turn=None, payload=None, binary=False, kind=None, arm=None):
        if op not in SERVER_OPS:
            raise Refused(f"Unknown server operation {op}")
        args = ["_server", op, "--workspace", str(self.workspace), "--loop", str(self.loop)]
        args += ["--round", str(round_)] if round_ is not None else []
        args += ["--turn", turn] if turn is not None else []
        args += ["--kind", kind] if kind is not None else []      # M1 only: BC argv bytes are unchanged
        args += ["--arm", arm] if arm is not None else []
        out = self.call(self.python("civ.unattended", *args), payload, op=op)
        return out if binary else json.loads(out)


# --- local coordinator ---------------------------------------------------------------

def bound_options(options):
    bound = {key: options[key] for key in BOUND}
    arm = options.get("arm") or ARM
    if arm not in (ARM, M1):
        raise Refused(f"arm must be {ARM} or {M1}")
    if arm == M1:
        bound["arm"] = M1   # absent for BC, so a BC case's bound bytes are unchanged
    if options.get(RESIDUAL_TURN):
        if arm != M1:
            raise Refused("--residual-turn is M1 only (BC has no helper turn)")
        bound[RESIDUAL_TURN] = True   # absent unless explicitly set, so existing bound bytes are unchanged
    claude_provider.exact_model(bound["model"])
    claude_provider.effort_level(bound["effort"])
    for key, top in (("model_timeout", 3600), ("ssh_timeout", 86400)):
        value = bound[key]
        if not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 < value <= top:
            raise Refused(f"{key} must be in (0, {top}]")
    if arm == M1:
        top = M1_RESIDUAL_MAX_TURNS if bound.get(RESIDUAL_TURN) else M1_MAX_TURNS
        if type(bound["max_turns"]) is not int or not 1 <= bound["max_turns"] <= top:
            raise Refused(f"max_turns must be 1..{top} (at most {M1_MAX_C_TURNS} contract rounds and one "
                          "helper batch" + ("" if top == M1_MAX_TURNS else
                                            " plus the opt-in residual batch") + "; also within the loop's own caps)")
    elif type(bound["max_turns"]) is not int or not 1 <= bound["max_turns"] <= BC_MAX_TURNS:
        raise Refused(f"max_turns must be 1..{BC_MAX_TURNS} (the BC loop allows at most {BC_MAX_TURNS} contract "
                      "rounds; also within the loop's own cap)")
    if bound["execution_class"] not in accounting.EXECUTION_CLASSES:
        raise Refused(f"execution_class must be one of {accounting.EXECUTION_CLASSES}")
    for key in ("workspace", "repository", "loop"):
        if not PurePosixPath(bound[key]).is_absolute():
            raise Refused(f"{key} must be an absolute server path")
        bound[key] = str(PurePosixPath(bound[key]))  # the form the loop itself reports
    if not isinstance(bound["case_id"], str) or not bound["case_id"].strip() or not bound["claude"]:
        raise Refused("case_id and claude must be nonempty")
    return bound


@contextlib.contextmanager
def case_lock(case):
    with open(case / ".lock", "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused(f"Another local process holds {case}") from None
        yield


def turn_caps(bound, info):
    """{kind: reservations allowed} from the loop's own bounds; an M1 loop never runs as BC or the reverse."""
    policy, m1 = info.get("policy") or {}, info.get("m1")
    rounds = policy.get("max_c_rounds", 0)
    if type(rounds) is not int or not 0 <= rounds <= BC_MAX_TURNS:   # the loop's own C cap, never above 10
        raise Refused(f"The loop's C budget {rounds!r} is not a count of at most {BC_MAX_TURNS}")
    if bound.get("arm") != M1:
        if m1 is not None:
            raise Refused("This loop is an M1 loop; it needs --arm M1 and never falls back to BC")
        return {"contract": rounds}
    if (not isinstance(m1, dict) or m1.get("max_h_batches") != 1 or m1.get("max_helpers") not in (1, 2)
            or rounds < 1):
        raise Refused("The loop is not an M1 loop with one helper batch (plus at most the opt-in residual and repair "
                      "batches) "
                      f"of at most 2 helpers: {m1!r}")
    if bound.get(RESIDUAL_TURN) and "residual_depth" not in m1:
        raise Refused("--residual-turn needs an M1 loop initialized with --residual-depth")
    # each opt-in extra batch of the loop (serv_bc_loop residual_depth / repair_refuted) is one more helper turn;
    # absent: unchanged. An opt-in batch cap (serv_bc_loop h_batch_cap) allows exactly that many helper turns.
    if "h_batch_cap" in m1:
        return {"contract": rounds, "helper": m1["h_batch_cap"]}
    return {"contract": rounds, "helper": m1["max_h_batches"] + ("residual_depth" in m1) + ("repair_refuted" in m1)}


def reserved_turns(case):
    folder = Path(case) / "turns"
    return sorted(p for p in folder.iterdir() if TURN.fullmatch(p.name)) if folder.is_dir() else []


def run(options, remote_factory=Remote):
    """Run one segment of one prepared case; returns its summary."""
    bound = bound_options(options)
    case = Path(options["case_dir"]).resolve()
    case.mkdir(parents=True, exist_ok=True)
    with case_lock(case):
        path = case / "case.json"
        config = read_json(path) if path.exists() else None
        sources = file_sources(Path(__file__).resolve().parent, LOCAL_SOURCES)
        if config is not None:
            changed = sorted(k for k in (*BOUND, "arm", RESIDUAL_TURN) if config["bound"].get(k) != bound.get(k))
            if changed:
                raise Refused(f"This case is bound to other {changed}; use a fresh case directory")
            if config["local_sources"] != sources:
                raise Refused("Local coordinator/provider sources changed since this case was bound")
        if (case / "inflight.json").exists():
            raise Refused("A remote step of this case may still be running (inflight.json); confirm it "
                          "is not, then run `reconcile` before resuming")
        (case / "segments").mkdir(exist_ok=True)
        previous = sorted(p.name for p in (case / "segments").iterdir())
        segment = case / "segments" / f"{len(previous) + 1:03d}-{uuid.uuid4().hex[:8]}"
        segment.mkdir()
        remote = remote_factory(bound["host"], bound["workspace"], bound["repository"], bound["loop"],
                                segment / "ssh", bound["ssh_timeout"])
        m1 = bound.get("arm") == M1
        try:
            fingerprint = remote.server("fingerprint", arm=M1) if m1 else remote.server("fingerprint")
            info = remote.server("loop")
        except RemoteFailed as exc:
            raise Refused(f"Server identity could not be read: {exc}") from None
        identity = {k: info.get(k) for k in ("job", "case_id", "boundary", "policy", "created_utc")}
        caps = turn_caps(bound, info)   # also refuses an M1 loop under BC and the reverse
        if m1:
            identity["m1"] = info["m1"]
            differ = [n for n in M1_SHARED_SOURCES if sources.get(n) != fingerprint.get(n)]
            if differ:   # before any reservation or paid turn
                raise Refused(f"Local and server {differ} differ, so the rendered prompt or response schema "
                              "would not be the one the server request binds; deploy identical sources")
        if config is None:
            if info.get("case_id") != bound["case_id"]:
                raise Refused(f"The loop belongs to case {info.get('case_id')!r}, not {bound['case_id']!r}")
            if bound["max_turns"] > sum(caps.values()):
                raise Refused("max_turns exceeds the loop's own contract-round bound" if not m1 else
                              f"max_turns exceeds the loop's own per-kind bounds {caps}")
            config = {"schema": SCHEMA, "kind": "unattended_serv_m1_case" if m1 else "unattended_serv_bc_case",
                      "case_run_id": uuid.uuid4().hex,
                      "session_id": str(uuid.uuid4()), "created_utc": now(), "bound": bound,
                      "loop_identity": identity, "local_sources": sources, "remote_sources": fingerprint}
            write_json_new(path, config)
        elif identity != config["loop_identity"] or fingerprint != config["remote_sources"]:
            raise Refused("The server loop identity or pinned server sources changed since this case was bound")
        owner = {"case_run_id": config["case_run_id"], "claimed_utc": now(), "local_host": socket.getfqdn(),
                 "local_case_dir": str(case)}
        try:
            claim = remote.server("claim", payload=accounting.json_bytes(owner))
        except RemoteFailed as exc:
            raise Refused(f"Server ownership could not be established: {exc}") from None
        if (claim.get("owner") or {}).get("case_run_id") != config["case_run_id"]:
            raise Refused("The loop is owned by another case run; nothing is removed automatically")
        fresh = (info.get("rounds"), info.get("log")) == (0, 0) and not previous \
            and not reserved_turns(case)
        return Segment(case, config, segment, remote, fresh).execute()


class Segment:
    def __init__(self, case, config, directory, remote, fresh):
        self.case, self.config, self.dir, self.remote, self.fresh = case, config, directory, remote, fresh
        self.bound, self.identity = config["bound"], config["loop_identity"]
        self.m1 = self.bound.get("arm") == M1
        self.arm = M1 if self.m1 else ARM
        self.caps = turn_caps(self.bound, self.identity)
        self.first = self.last = None
        self.last_fresh, self.submitted, self.uncertain = False, None, False
        self.steps, self.turns, self.tasks = 0, {}, []
        self.experiment_id = None

    @property
    def remote_uncertain(self):
        """An uncertain step, or a marker left by any exit from a mutating step."""
        return self.uncertain or (self.case / "inflight.json").exists()

    # envelope ------------------------------------------------------------------
    def execute(self):
        b = self.bound
        recorder = accounting.Recorder(self.case / "accounting", b["execution_class"])
        scope = SCOPE_FRESH if self.fresh else SCOPE_CONTINUATION
        identities = {"local": self.config["local_sources"], "remote": self.config["remote_sources"]}
        resource_policy = {
            "simultaneous_jasper_processes": 1, "simultaneous_model_sessions": 1,
            "simultaneous_coordinator_steps": 1, "max_model_turns": b["max_turns"],
            "model_timeout_seconds": b["model_timeout"], "ssh_timeout_seconds": b["ssh_timeout"],
            "controller_policy": self.identity["policy"],
            "note": "Loop phases run one at a time; each Jasper call keeps the prepared job's engine "
                    "jobs and the server runner's shared global cap of 10."}
        if self.m1:
            resource_policy.update(max_model_turns_by_kind=dict(self.caps), controller_m1=self.identity["m1"])
        experiment = accounting.Experiment.begin(
            recorder, case_id=b["case_id"], arm=self.arm, targets=TARGETS, execution_mode="serial",
            resource_policy=resource_policy,
            provenance={"source_sha256": digest(accounting.json_bytes(identities))},
            settings={"bound": b, "loop_identity": self.identity, "case_run_id": self.config["case_run_id"],
                      "session_id": self.config["session_id"], "sources": identities},
            note=scope)
        self.experiment_id = experiment.experiment_id
        write_json_new(self.dir / "segment.json", {"experiment_id": self.experiment_id, "scope": scope,
                                                   "fresh_empty_loop": self.fresh, "started_utc": now()})
        outcome, error, stop, interrupted = "error", None, None, False
        try:
            outcome = self.drive()
        except Stop as exc:
            stop, outcome = exc, "stopped:" + exc.reason
        except BaseException as exc:
            error = f"{type(exc).__name__}: {exc}"
            interrupted = not isinstance(exc, Exception)
            outcome = "cancelled" if interrupted else "error"
            raise
        finally:
            # No further remote call after an interrupt; the native contribution is then unknown.
            final = self.last if self.last_fresh else (None if interrupted else self.final_status())
            for task in self.tasks:
                experiment.add_task(task)
            record = experiment.finish(
                outcome=outcome, completion_route="unattended_serv_m1" if self.m1 else "unattended_serv_bc",
                error=error,
                case_verdict=(final or {}).get("outcome"),
                artifacts={"segment": str(self.dir), "summary": str(self.dir / "summary.json")})
            summary = self.summary(record, final, stop, outcome, scope)
            write_json_new(self.dir / "summary.json", summary)
        return summary

    def final_status(self):
        try:
            out = self.remote.controller("status")
            return out if isinstance(out, dict) and out.get("job") == self.identity["job"] else None
        except Exception:  # the summary reports the native contribution as unknown
            return None

    # driving -------------------------------------------------------------------
    def drive(self):
        for _ in range(MAX_ITERATIONS):
            status = self.status()
            if status["status"] == "finished":
                return "finished:" + str(status.get("outcome"))
            self.stopped(status)
            if status["status"] == "next":
                self.stopped(self.step())
                continue
            if status["request_sha256"] == self.submitted:
                raise Stop("response_not_consumed", request_sha256=self.submitted)
            out = self.step(self.turn(status))
            self.submitted = status["request_sha256"]
            self.stopped(out)
        raise Stop("iteration_bound")

    @staticmethod
    def stopped(out):
        """A controller stop (from status or from the step that hit it) ends this segment."""
        if out["status"] == "stopped":
            raise Stop("controller_stopped", controller_stage=out.get("stage"),
                       controller_reason=out.get("reason"))

    def check(self, out):
        if not isinstance(out, dict) or out.get("status") not in STATUSES:
            raise Stop("controller_output_unrecognized")
        if out.get("job") != self.identity["job"] or out.get("policy") != self.identity["policy"]:
            raise Stop("controller_identity_mismatch", job=out.get("job"))
        if out["status"] == "awaiting_response":
            r, kind = out.get("round"), out.get("kind")
            spec = KINDS.get(kind) if self.m1 or kind == "contract" else None
            # An M1 round index is not a contract count: one round may hold the helper batch.
            top = self.caps["contract"] + (self.caps["helper"] + 1 if self.m1 else 0)
            if (spec is None or type(r) is not int or not 1 <= r <= top
                    or not SHA.fullmatch(str(out.get("request_sha256")))
                    or out.get("request_path") != f"{self.bound['loop']}/requests/{spec['request'].format(r=r)}"
                    or out.get(spec["who"]) not in TARGETS):
                details = {"kind": kind} if self.m1 else {}
                raise Stop("controller_request_unrecognized", round=r, request_path=out.get("request_path"),
                           **details)
        return out

    def status(self):
        try:
            out = self.remote.controller("status")
        except (RemoteFailed, ValueError) as exc:
            raise Stop("remote_status_failed", error=str(exc), journal=getattr(exc, "journal", None))
        self.check(out)
        self.first = self.first or out
        self.last, self.last_fresh = out, True
        return out

    def step(self, turn=None):
        """One mutating controller step, bracketed by inflight.json, never repeated here."""
        extra = () if turn is None else (
            "--response", turn["response"], "--request-sha256", turn["request_sha256"],
            "--response-origin", ORIGIN.format(model=self.bound["model"]), "--artifacts", turn["artifacts"])
        if turn is not None and turn.get("kind") == "helper":
            # The exact turn `verify` checked; the controller re-binds it through cti.provider_binding.
            extra += ("--declared-model", self.bound["model"], "--declared-effort", self.bound["effort"],
                      "--declared-session", self.config["session_id"])
        marker = self.case / "inflight.json"
        self.steps += 1
        write_json_new(marker, {"segment": self.dir.name, "step": self.steps, "started_utc": now(),
                                "with_response": turn is not None,
                                "request_sha256": turn and turn["request_sha256"], "turn": turn and turn["turn"]})
        self.last_fresh = False
        try:
            out = self.remote.controller("step", *extra)
        except (RemoteFailed, ValueError) as exc:
            self.uncertain = True
            raise Stop("remote_step_uncertain", error=str(exc), journal=getattr(exc, "journal", None),
                       note="inflight.json and server ownership are retained; confirm that no remote step "
                            "is running, then `reconcile`; the next run resumes from controller state")
        try:
            self.check(out)
        except Stop:
            self.uncertain = True
            raise
        record = self.dir / f"step-{self.steps:02d}.inflight.json"
        os.link(marker, record)  # no clobber; the marker's content is preserved
        os.unlink(marker)
        write_json_new(self.dir / f"step-{self.steps:02d}.result.json",
                       {"finished_utc": now(), "status": out.get("status"), "outcome": out.get("outcome")})
        return out

    # model turn ----------------------------------------------------------------
    def turn(self, status):
        b, r, sha = self.bound, status["round"], status["request_sha256"]
        kind = status["kind"]
        spec = KINDS[kind]
        name = f"{spec['turn']}-{r}-{sha[:16]}"
        directory = self.case / "turns" / name
        if not directory.exists():
            earlier = reserved_turns(self.case)
            if len(earlier) >= b["max_turns"]:
                raise Stop("turn_budget_exhausted", reserved_turns=len(earlier), max_turns=b["max_turns"])
            if self.m1:
                used = sum(1 for p in earlier if TURN.fullmatch(p.name).group(1) == spec["turn"])
                if used >= self.caps[kind]:
                    raise Stop("turn_budget_exhausted", kind=kind, reserved_turns=used, max_turns=self.caps[kind])
            for other in earlier:
                self.checked(other, launched=False)
            try:
                raw = self.remote.server("request", round_=r, binary=True, kind=kind if self.m1 else None)
            except RemoteFailed as exc:
                raise Stop("remote_request_read_failed", error=str(exc), journal=exc.journal)
            if digest(raw) != sha:
                raise Stop("request_hash_mismatch", expected=sha, observed=digest(raw))
            request = claude_provider.read_request(raw)
            if claude_provider.request_task(request) != spec["task"]:
                raise Stop("request_kind_mismatch" if self.m1 else "request_not_a_contract_request",
                           **({"kind": kind, "task": request.task} if self.m1 else {}))
            if kind == "helper" and request.max_candidates > self.identity["m1"]["max_helpers"]:
                raise Stop("helper_request_over_bound", max_candidates=request.max_candidates,
                           max_helpers=self.identity["m1"]["max_helpers"])
            self.launch(directory, raw, r, sha, status[spec["who"]], "resume" if earlier else "new", kind)
            response = self.checked(directory, launched=True)
        else:
            response = self.checked(directory, launched=False)
        reservation = read_json(directory / "reservation.json")
        server = self.stage(directory, name, reservation, response)
        out = {"turn": name, "request_sha256": sha, "response": f"{server}/provider/{RESPONSE_FILE}",
               "artifacts": f"{server}/provider"}
        if self.m1:
            out["kind"] = kind
        return out

    def launch(self, directory, raw, r, sha, driver, mode, kind="contract"):
        b = self.bound
        directory.parent.mkdir(exist_ok=True)
        directory.mkdir()  # the exclusive reservation of one possibly paid turn
        reservation = {
            "round": r, "request_sha256": sha, "driver": driver, "session_id": self.config["session_id"],
            "session_mode": mode, "segment": self.dir.name, "experiment_id": self.experiment_id,
            "reserved_utc": now()}
        if self.m1:
            reservation["kind"] = kind
        write_json_new(directory / "reservation.json", reservation)
        write_new(directory / "request.json", raw)
        self.turns[directory.name] = {"turn": directory.name, "launched_this_segment": True, "verified": False}
        argv = [sys.executable, "-c", BOOTSTRAP, str(SRC_ROOT), "--claude", b["claude"], "--model", b["model"],
                "--effort", b["effort"], "--artifact-dir", str(directory / "provider"),
                "--timeout", repr(float(b["model_timeout"])),
                "--session-id" if mode == "new" else "--resume", self.config["session_id"],
                "--accounting-dir", str(self.case / "accounting"), "--execution-class", b["execution_class"],
                "--case-id", b["case_id"], "--arm", self.arm, "--purpose", KINDS[kind]["purpose"],
                "--group-id", self.experiment_id,
                "--bound-request-sha256", sha, "--target", driver, "--iteration", str(r)]
        code, timed_out, error, launch, started = None, False, None, "exited", time.monotonic()
        try:
            with (directory / "stdout.bin").open("xb") as out, (directory / "stderr.txt").open("xb") as err:
                try:
                    code = subprocess.run(argv, input=raw, stdout=out, stderr=err, check=False,
                                          timeout=b["model_timeout"] + PROVIDER_GRACE_SECONDS).returncode
                except subprocess.TimeoutExpired:
                    timed_out, launch = True, "killed_at_coordinator_timeout"
        except OSError as exc:  # no provider process ran
            error, launch = f"{type(exc).__name__}: {exc}", "not_started"
        except BaseException as exc:  # interrupted: the provider (and a model turn) may have run
            error, launch = f"{type(exc).__name__}: {exc}", "interrupted_unknown"
            raise
        finally:
            write_json_new(directory / "result.json", {
                "returncode": code, "timed_out": timed_out, "error": error, "launch": launch, "argv": argv,
                "provider_process_seconds": time.monotonic() - started})
            task = self.task_record(sha)
            if task is not None and task.get("state") == "finished":
                self.tasks.append(task)
        if code != 0:
            raise Stop("model_turn_failed", turn=directory.name, returncode=code, timed_out=timed_out,
                       error=error, note="no automatic retry; the reservation and every provider record are kept")

    def checked(self, directory, launched):
        """`verify`, keeping a visible row for this segment whether or not it passes."""
        row = self.turns.setdefault(directory.name, {"turn": directory.name, "launched_this_segment": launched,
                                                     "verified": False})
        try:
            response = self.verify(directory)
        except Stop as exc:
            row["problems"] = exc.details.get("problems")
            raise
        row["verified"] = True
        return response

    def verify(self, directory):
        """The exact normalized response of one complete, verified turn, or Stop."""
        problems = []
        try:
            reservation = read_json(directory / "reservation.json")
            raw = (directory / "request.json").read_bytes()
            provider = directory / "provider"
            response = (provider / RESPONSE_FILE).read_bytes()
        except (OSError, ValueError) as exc:
            raise Stop("turn_unverified", turn=directory.name, problems=[f"incomplete turn: {exc}"])
        sha = reservation.get("request_sha256")
        kind = reservation.get("kind", "contract") if self.m1 else "contract"
        if (self.m1 and "kind" not in reservation) or kind not in KINDS:
            raise Stop("turn_unverified", turn=directory.name, problems=["the reservation names no known kind"])
        expected = {"model": self.bound["model"], "effort": self.bound["effort"],
                    "session_id": self.config["session_id"], "session_mode": reservation.get("session_mode"),
                    "task": KINDS[kind]["task"], "request_sha256": sha, "response_sha256": digest(response)}
        evidence = read_turn_evidence(provider, expected=expected)
        problems += evidence["problems"] + evidence["conflicts"]
        if reservation.get("session_id") != self.config["session_id"]:
            problems.append("reservation names another session")
        name = f"{KINDS[kind]['turn']}-{reservation.get('round')}-{str(sha)[:16]}"
        if digest(raw) != sha or directory.name != name:
            problems.append("reserved request bytes or name differ from the reservation")
        if not evidence["completion_usable"] or (evidence["completed_turns"] or {}).get("count") != 1:
            problems.append("no usable completion record of exactly one completed turn")
        if evidence["present"].get("rejection.json") or evidence["present"].get("validation.json"):
            problems.append("the provider recorded a rejection")
        try:
            generation.validate_response(claude_provider.read_request(raw), response)
        except (ValueError, RecursionError) as exc:
            problems.append(f"normalized response does not validate: {exc}")
        result = directory / "result.json"
        if result.exists():
            launch = read_json(result)
            if launch.get("returncode") != 0 or (directory / "stdout.bin").read_bytes() != response:
                problems.append("the provider process did not return exactly this response")
        if problems:
            raise Stop("turn_unverified", turn=directory.name, problems=problems,
                       note="a possibly paid turn is never regenerated automatically")
        return response

    def stage(self, directory, name, reservation, response):
        provider, files = directory / "provider", {}
        for entry in sorted(os.listdir(provider)):
            mode = os.lstat(provider / entry)
            if entry not in UPLOAD or not stat.S_ISREG(mode.st_mode) or mode.st_size > MAX_UPLOAD_BYTES:
                raise Stop("unexpected_provider_file", turn=name, file=entry)
            files[entry] = (provider / entry).read_bytes()
        manifest = {"schema": SCHEMA, "case_run_id": self.config["case_run_id"], "turn": name,
                    "round": reservation["round"], "request_sha256": reservation["request_sha256"],
                    "response_sha256": digest(response), "session_id": self.config["session_id"],
                    "session_mode": reservation["session_mode"], "model": self.bound["model"],
                    "effort": self.bound["effort"], "files": {n: digest(d) for n, d in files.items()}}
        if self.m1:
            manifest["kind"] = reservation["kind"]
        payload = accounting.json_bytes({"manifest": manifest, "files": {
            n: base64.b64encode(d).decode("ascii") for n, d in files.items()}})
        try:
            self.remote.server("stage", turn=name, payload=payload)
            back = self.remote.server("digests", turn=name)
        except (RemoteFailed, ValueError) as exc:
            raise Stop("upload_failed", turn=name, error=str(exc), journal=getattr(exc, "journal", None),
                       note="idempotent: a later run completes missing files; differing files stop it")
        if back != {"files": manifest["files"], "manifest_sha256": digest(accounting.json_bytes(manifest))}:
            raise Stop("upload_readback_mismatch", turn=name)
        return f"{self.bound['loop']}/unattended/turns/{name}"

    def task_record(self, sha):
        """This segment's accounting task for one request: its final record, else its start-only record."""
        folder, started = self.case / "accounting" / "tasks", None
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            try:
                record = read_json(path)
            except (OSError, ValueError):
                continue
            if record.get("group_id") != self.experiment_id or \
                    (record.get("qualifiers") or {}).get("bound_request_sha256") != sha:
                continue
            if not path.name.endswith(".start.json"):
                return record
            started = started or record
        return started

    # summary -------------------------------------------------------------------
    def summary(self, record, final, stop, outcome, scope):
        by_op = {}
        for span in self.remote.spans:
            entry = by_op.setdefault(span["op"], {"count": 0, "seconds": 0.0})
            entry["count"] += 1
            entry["seconds"] += span["seconds"]
        reconciled = (self.case / "reconciled").is_dir() and any((self.case / "reconciled").iterdir())
        extra = {"arm": M1, "controller_m1": self.identity["m1"]} if self.m1 else {}
        return {**extra,
            "schema": SCHEMA, "case_run_id": self.config["case_run_id"], "segment": self.dir.name,
            "experiment_id": self.experiment_id, "outcome": outcome,
            "stop": None if stop is None else {"reason": stop.reason, **stop.details},
            "scope": scope, "fresh_empty_loop": self.fresh,
            "uninterrupted_prepared_loop_envelope": bool(
                self.fresh and outcome.startswith("finished:") and not self.remote_uncertain),
            "inflight_marker_retained": (self.case / "inflight.json").exists(),
            "envelope": {"seconds": record.get("case_latency_seconds"),
                         "status": record.get("case_latency_status"), "includes": accounting.LATENCY_INCLUDES},
            "ssh": {"calls": list(self.remote.spans), "by_op": by_op},
            "native": self.native(final, reconciled),
            "model": self.model_turns(),
            "controller_model_pause_seconds": {"values": (final or {}).get("model_pause_seconds"),
                                               "note": PAUSE_NOTE},
            "nesting": NESTING, "final_status": final,
        }

    def native(self, final, reconciled):
        reasons = []
        if final is None or self.first is None:
            return {"known": False, "complete": False, "reasons": ["controller status unavailable"]}
        before = {c.get("phase") for c in self.first.get("native_calls") or []}
        calls = final.get("native_calls") or []
        this = [c for c in calls if c.get("phase") not in before]
        seconds = [c.get("seconds") for c in this]
        known = all(isinstance(s, (int, float)) for s in seconds)
        if before:
            reasons.append("phases before this segment belong to earlier work and are not in this envelope")
        if self.remote_uncertain:
            reasons.append("a step of this segment ended uncertain or was interrupted; phases it may have "
                           "launched outside the loop index are not counted")
        if reconciled:
            reasons.append("this case has reconciled uncertain steps; orphan phases are not counted")
        if not known:
            reasons.append("some phase span is unknown")
        return {"known": True, "complete": not reasons, "reasons": reasons,
                "loop_phases": len(calls), "loop_external_call_seconds": final.get("external_call_seconds"),
                "phases_before_segment": len(before), "phases_this_segment": this,
                "this_segment_seconds": sum(seconds) if known else None}

    def model_turns(self):
        """One row per reservation this segment launched or checked, read back from its own files."""
        rows, process = [], []
        for name, turn in self.turns.items():
            directory, row = self.case / "turns" / name, dict(turn)
            reservation = optional_json(directory / "reservation.json") or {}
            row.update(round=reservation.get("round"), session_mode=reservation.get("session_mode"))
            if self.m1:
                row["kind"] = reservation.get("kind")
            if turn["launched_this_segment"]:
                launch = optional_json(directory / "result.json")
                task = self.task_record(reservation.get("request_sha256"))
                row["process"] = {k: launch.get(k) for k in ("launch", "returncode", "timed_out", "error",
                                                              "provider_process_seconds")} if launch else \
                    {"launch": "unknown", "provider_process_seconds": None, "note": "no launch result was written"}
                row["task"] = None if task is None else {
                    "task_id": task.get("task_id"), "state": task.get("state"),
                    "process_status": task.get("process_status"),
                    "completed_turns": (task.get("completed_turns") or {}).get("count"),
                    "usage_known": (task.get("model") or {}).get("usage_known"),
                    "wrapper_seconds": next((i["seconds"] for i in task.get("intervals", [])
                                             if i["name"] == "wrapper_span"), None)}
                process.append(row["process"]["provider_process_seconds"])
            rows.append(row)
        known = all(isinstance(s, (int, float)) for s in process)
        extra = {"by_kind": {kind: {"launched_this_segment": sum(1 for r in rows if r.get("kind") == kind
                                                                 and r["launched_this_segment"]),
                                    "verified_this_segment": sum(1 for r in rows if r.get("kind") == kind
                                                                 and r["launched_this_segment"] and r["verified"]),
                                    "reserved_in_case": sum(1 for p in reserved_turns(self.case)
                                                            if TURN.fullmatch(p.name).group(1) == spec["turn"]),
                                    "cap": self.caps[kind]}
                             for kind, spec in KINDS.items()}} if self.m1 else {}
        return {**extra, "turns": rows,
                "launched_this_segment": len(process),
                "verified_this_segment": sum(1 for r in rows if r["launched_this_segment"] and r["verified"]),
                "provider_process_seconds_this_segment": sum(process) if known else None,
                "note": "Launched turns are counted whether they completed, failed or were interrupted; a "
                        "turn's accounting wrapper span is nested in its provider-process span and never "
                        "added to it. Unknown usage stays unknown. Rows not launched here were checked "
                        "or reused and carry no time; their spans belong to the segment that launched them."}


def reconcile(case_dir, note):
    case = Path(case_dir).resolve()
    with case_lock(case):
        marker = case / "inflight.json"
        if not marker.exists():
            raise Refused("Nothing to reconcile")
        folder = case / "reconciled"
        folder.mkdir(exist_ok=True)
        name = uuid.uuid4().hex
        os.link(marker, folder / f"{name}.inflight.json")
        write_json_new(folder / f"{name}.json", {"reconciled_utc": now(), "note": note, "confirmation":
                       "the operator confirmed that no remote step of this case is still running"})
        os.unlink(marker)
        return {"reconciled": name}


def main(argv=None, remote_factory=Remote):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["_server"]:
        return server_main(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    actions = parser.add_subparsers(dest="action", required=True)
    go = actions.add_parser("run", help="run or resume one prepared BC case")
    fix = actions.add_parser("reconcile", help="record that no remote step of this case is still running")
    for command in (go, fix):
        command.add_argument("--case-dir", required=True)
    for flag in ("host", "workspace", "repository", "loop", "case-id", "model"):
        go.add_argument(f"--{flag}", required=True)
    go.add_argument("--effort", choices=claude_provider.EFFORTS, required=True)
    go.add_argument("--claude", default="claude")
    go.add_argument("--model-timeout", type=float, required=True)
    go.add_argument("--ssh-timeout", type=float, required=True)
    go.add_argument("--max-turns", type=int, required=True,
                    help=f"paid model turns: BC 1..{BC_MAX_TURNS}, M1 1..{M1_MAX_TURNS} (1..{M1_RESIDUAL_MAX_TURNS} "
                         "with --residual-turn), and never above the loop's own C (+ helper) caps")
    go.add_argument("--execution-class", choices=accounting.EXECUTION_CLASSES, required=True)
    go.add_argument("--arm", choices=(ARM, M1), default=ARM, help="M1: contract and helper turns of one M1 loop")
    go.add_argument("--residual-turn", action="store_true",
                    help="M1 only, explicit opt-in: allow one more helper turn (at most "
                         f"{M1_RESIDUAL_MAX_TURNS}) for a loop initialized with --residual-depth; fixed when the "
                         "case is first bound")
    fix.add_argument("--confirm-no-remote-step", action="store_true", required=True)
    fix.add_argument("--note", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "reconcile":
            print(json.dumps(reconcile(args.case_dir, args.note)))
            return 0
        summary = run(vars(args), remote_factory)
    except (Refused, OSError) as exc:
        print(f"unattended BC refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0 if summary["outcome"].startswith("finished:") else 2


if __name__ == "__main__":
    raise SystemExit(main())
