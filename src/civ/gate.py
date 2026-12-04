"""Fail-closed distributed run cap using atomic directory creation on shared NFS.

No time-based stale-lock eviction: a slow or disconnected job must retain its slot.
After SIGKILL, an operator must verify host/PID termination before clearing a slot.

The global ceiling is ``MAX_SLOTS`` concurrent runs across all servers sharing the
root. Slot names are unchanged, so an older client capped at five still claims
only ``slot-0`` .. ``slot-4`` in the same namespace a current client scans as
``slot-0`` .. ``slot-9``; mixed clients therefore never exceed ``MAX_SLOTS``.
The ceiling is not a target: callers start only the runs they need.
"""
import json
import os
from pathlib import Path
import socket
import time
import uuid


MAX_SLOTS = 10


class RunGate:
    def __init__(self, root, slots=MAX_SLOTS, wait_seconds=300, poll_seconds=0.2):
        if type(slots) is not int or not 1 <= slots <= MAX_SLOTS:
            raise ValueError("The shared Jasper cap must be between 1 and %d" % MAX_SLOTS)
        self.root = Path(root)
        self.slots = slots
        self.wait_seconds = wait_seconds
        self.poll_seconds = poll_seconds
        self.token = uuid.uuid4().hex
        self.slot = None

    def acquire(self, run_id):
        self.root.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.wait_seconds
        while True:
            for index in range(self.slots):
                candidate = self.root / ("slot-%d" % index)
                try:
                    candidate.mkdir()
                except FileExistsError:
                    continue
                self.slot = candidate
                # A failure writing ownership intentionally leaves a reserved slot.
                (candidate / "owner.json").write_text(json.dumps({
                    "token": self.token, "hostname": socket.getfqdn(),
                    "runner_pid": os.getpid(), "run_id": run_id,
                    "acquired_unix": time.time(),
                }, indent=2) + "\n")
                return candidate
            if time.monotonic() >= deadline:
                raise TimeoutError("All shared Jasper slots are occupied")
            time.sleep(self.poll_seconds)

    def release(self):
        if self.slot is None:
            return
        owner_path = self.slot / "owner.json"
        owner = json.loads(owner_path.read_text())
        if owner.get("token") != self.token:
            raise RuntimeError("Refusing to release another run's slot")
        owner_path.unlink()
        self.slot.rmdir()
        self.slot = None
