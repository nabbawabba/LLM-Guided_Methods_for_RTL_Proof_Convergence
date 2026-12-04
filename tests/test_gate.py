import json
import multiprocessing
from pathlib import Path
import tempfile
import time
import unittest
from civ.gate import MAX_SLOTS, RunGate


# The cap an older client was built with; it claims only slot-0 .. slot-4.
OLD_CLIENT_SLOTS = 5


def contender(root, active, maximum, mutex, slots=2, claimed=None):
    gate = RunGate(root, slots=slots, wait_seconds=20, poll_seconds=.01)
    gate.acquire("test")
    try:
        with mutex:
            active.value += 1
            maximum.value = max(maximum.value, active.value)
            if claimed is not None:
                claimed.value = max(claimed.value, int(gate.slot.name.split("-")[1]))
        time.sleep(.08)
        with mutex:
            active.value -= 1
    finally:
        gate.release()


def fill(root, count, slots=MAX_SLOTS):
    gates = []
    for index in range(count):
        gate = RunGate(root, slots=slots, wait_seconds=0)
        gate.acquire("holder-%d" % index)
        gates.append(gate)
    return gates


class GateTests(unittest.TestCase):
    def test_competing_processes_respect_cap(self):
        with tempfile.TemporaryDirectory() as root:
            ctx = multiprocessing.get_context("spawn")
            active, maximum = ctx.Value("i", 0), ctx.Value("i", 0)
            mutex = ctx.Lock()
            jobs = [ctx.Process(target=contender, args=(root, active, maximum, mutex)) for _ in range(7)]
            for job in jobs: job.start()
            for job in jobs:
                job.join(15)
                self.assertEqual(job.exitcode, 0)
            self.assertLessEqual(maximum.value, 2)
            self.assertGreater(maximum.value, 0)
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_full_slots_timeout_without_eviction(self):
        with tempfile.TemporaryDirectory() as root:
            first = RunGate(root, slots=1)
            first.acquire("owner")
            with self.assertRaises(TimeoutError):
                RunGate(root, slots=1, wait_seconds=0).acquire("waiter")
            self.assertEqual(json.loads((first.slot / "owner.json").read_text())["run_id"], "owner")
            first.release()

    def test_cannot_release_other_owner(self):
        with tempfile.TemporaryDirectory() as root:
            gate = RunGate(root, slots=1)
            gate.acquire("owner")
            (gate.slot / "owner.json").write_text('{"token":"different"}')
            with self.assertRaises(RuntimeError): gate.release()

    def test_default_ceiling_is_ten_and_bounded(self):
        self.assertEqual(MAX_SLOTS, 10)
        self.assertEqual(RunGate("unused").slots, 10)
        for slots in (1, OLD_CLIENT_SLOTS, 10):
            self.assertEqual(RunGate("unused", slots=slots).slots, slots)
        for slots in (0, 11, -1, 10.0, True, "10"):
            with self.subTest(slots=slots), self.assertRaises(ValueError):
                RunGate("unused", slots=slots)

    def test_full_ten_slot_gate_times_out_and_keeps_every_owner(self):
        with tempfile.TemporaryDirectory() as root:
            holders = fill(root, MAX_SLOTS)
            self.assertEqual(sorted(p.name for p in Path(root).iterdir()),
                             sorted("slot-%d" % i for i in range(MAX_SLOTS)))
            waiter = RunGate(root, wait_seconds=0)
            with self.assertRaises(TimeoutError):
                waiter.acquire("eleventh")
            self.assertIsNone(waiter.slot)
            # No eviction: each holder still owns exactly its own slot.
            for index, gate in enumerate(holders):
                owner = json.loads((gate.slot / "owner.json").read_text())
                self.assertEqual((owner["run_id"], owner["token"]), ("holder-%d" % index, gate.token))
            # One release frees exactly one slot, which the next run takes.
            freed = holders[7].slot
            holders[7].release()
            self.assertEqual(waiter.acquire("eleventh"), freed)
            for gate in holders[:7] + holders[8:] + [waiter]:
                gate.release()
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_old_clients_share_the_same_namespace(self):
        with tempfile.TemporaryDirectory() as root:
            old = fill(root, OLD_CLIENT_SLOTS, slots=OLD_CLIENT_SLOTS)
            self.assertEqual([g.slot.name for g in old], ["slot-%d" % i for i in range(5)])
            # A sixth old client sees its whole range taken; it never scans higher.
            with self.assertRaises(TimeoutError):
                RunGate(root, slots=OLD_CLIENT_SLOTS, wait_seconds=0).acquire("old-6")
            # New clients take the remaining five, and the shared total stops at ten.
            new = fill(root, MAX_SLOTS - OLD_CLIENT_SLOTS)
            self.assertEqual([g.slot.name for g in new], ["slot-%d" % i for i in range(5, 10)])
            with self.assertRaises(TimeoutError):
                RunGate(root, wait_seconds=0).acquire("new-11")
            self.assertEqual(len(list(Path(root).iterdir())), MAX_SLOTS)
            # An old-client slot freed is reusable by either client kind.
            old[2].release()
            reused = RunGate(root, wait_seconds=0)
            self.assertEqual(reused.acquire("new-reuse").name, "slot-2")
            for gate in old[:2] + old[3:] + new + [reused]:
                gate.release()

    def test_new_clients_holding_low_slots_block_old_clients(self):
        with tempfile.TemporaryDirectory() as root:
            new = fill(root, OLD_CLIENT_SLOTS)
            with self.assertRaises(TimeoutError):
                RunGate(root, slots=OLD_CLIENT_SLOTS, wait_seconds=0).acquire("old")
            for gate in new:
                gate.release()

    def test_mixed_old_and_new_processes_never_exceed_ten(self):
        with tempfile.TemporaryDirectory() as root:
            ctx = multiprocessing.get_context("spawn")
            active, maximum = ctx.Value("i", 0), ctx.Value("i", 0)
            old_highest = ctx.Value("i", -1)
            mutex = ctx.Lock()
            jobs = [ctx.Process(target=contender,
                                args=(root, active, maximum, mutex, OLD_CLIENT_SLOTS, old_highest))
                    for _ in range(8)]
            jobs += [ctx.Process(target=contender, args=(root, active, maximum, mutex, MAX_SLOTS))
                     for _ in range(14)]
            for job in jobs: job.start()
            for job in jobs:
                job.join(30)
                self.assertEqual(job.exitcode, 0)
            self.assertLessEqual(maximum.value, MAX_SLOTS)
            self.assertGreater(maximum.value, 0)
            self.assertLess(old_highest.value, OLD_CLIENT_SLOTS)
            self.assertEqual(list(Path(root).iterdir()), [])


if __name__ == "__main__": unittest.main()
