from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from civ import exchange
from civ.generation import GenerationRequest, GenerationResult, digest, json_bytes


MODEL = "configured-model"


def make_request(target="P"):
    return GenerationRequest.create(
        instructions="Propose one helper",
        context={"sources": {"toy.sv": "module toy; endmodule"},
                 "target": target, "environment": "E", "clock": "clk", "reset": "rst",
                 "trace": {"tag": "SST"}, "context_sha256": "f" * 64},
        max_candidates=1,
    )


def answer(expression, *, metadata=True):
    value = {"candidates": [
        {"id": "h_q_zero", "expression": expression, "rationale": "test", "signals": ["q"]},
    ]}
    if metadata:
        value.update(model_id=MODEL, backend_id="codex-cli", usage={"input_tokens": 21, "output_tokens": 5})
    return json_bytes(value)


def response(record, claim, request, expression="q == 0"):
    return exchange.envelope(
        record, claim,
        GenerationResult(
            request, answer(expression), "codex-cli", 0.04, "generated",
            model_id=MODEL, usage=(("input_tokens", 21), ("output_tokens", 5)), returncode=0,
        ),
    )


class ExchangeTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.mailbox = exchange.Mailbox(self.root)
        self.request = make_request()

    def wait_pending(self):
        limit = time.monotonic() + 2
        while time.monotonic() < limit:
            pending = self.mailbox.list_status()
            if pending:
                return pending[0]
            time.sleep(.005)
        self.fail("Mailbox never became visible")

    def test_read_only_list_and_uuid_confinement(self):
        self.assertEqual(self.mailbox.list_status(), [])
        self.assertFalse(self.mailbox.root.exists())
        with self.assertRaises(ValueError):
            self.mailbox.job("../secrets")
        self.mailbox.root.mkdir(parents=True)
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.mailbox.root / ("a" * 32)).symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.mailbox.job("a" * 32)

    def test_exact_request_hash_claim_and_generated_result(self):
        provider = exchange.ExchangeProvider(self.root, owner="M1", timeout=2, poll_seconds=.005)
        with ThreadPoolExecutor() as pool:
            work = pool.submit(provider.generate, self.request)
            record = self.wait_pending()
            job = self.mailbox.job(record["mailbox_id"])
            self.assertEqual(record["proof_context_sha256"], "f" * 64)
            self.assertEqual(record["owner"], "M1")
            self.assertEqual(self.mailbox.request(job, record).payload, self.request.payload)
            claim = self.mailbox.claim(job, MODEL)
            grant = self.mailbox.await_grant(job, record, claim)
            self.assertGreater(grant["remaining_server_seconds"], 0)
            good = response(record, claim, self.request)
            wrong = json.loads(good)
            for field, value in (("mailbox_id", "0" * 32), ("claim_token", "0" * 32),
                                 ("request_sha256", digest(make_request("different").payload))):
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "bind"):
                    self.mailbox.respond(job, json_bytes(dict(wrong, **{field: value})))
            self.assertFalse((job / "response.json").exists())
            self.mailbox.respond(job, good)
            result = work.result(timeout=2)
        self.assertEqual(result.outcome, "generated")
        self.assertEqual(result.candidates[0].expression, "q == 0")
        self.assertEqual(result.stdout, answer("q == 0"))
        self.assertEqual(dict(result.usage), {"input_tokens": 21, "output_tokens": 5})
        self.assertEqual((job / "generation/request.json").read_bytes(), self.request.payload)
        self.assertEqual(self.mailbox.status(job)["model_elapsed_seconds"], .04)
        self.assertEqual(self.mailbox.status(job)["provider_elapsed_seconds"], result.elapsed_seconds)

    def test_competing_claims_and_publications_do_not_overwrite(self):
        job, record = self.mailbox.create(self.request, "M2", 3)

        def compete(operation):
            barrier = threading.Barrier(2)

            def once(number):
                barrier.wait()
                try:
                    return operation(number)
                except FileExistsError:
                    return None

            with ThreadPoolExecutor(2) as pool:
                return list(pool.map(once, (0, 1)))

        claims = [value for value in compete(lambda _: self.mailbox.claim(job, MODEL)) if value]
        self.assertEqual(len(claims), 1)
        claim = claims[0]
        self.mailbox.grant(job, claim, 2)
        blobs = [response(record, claim, self.request, f"q == {value}") for value in (0, 1)]
        receipts = [value for value in compete(lambda index: self.mailbox.respond(job, blobs[index])) if value]
        self.assertEqual(len(receipts), 1)
        actual = (job / "response.json").read_bytes()
        self.assertIn(actual, blobs)
        self.assertEqual(receipts[0]["response_sha256"], digest(actual))
        with self.assertRaises(FileExistsError):
            self.mailbox.respond(job, blobs[blobs.index(actual) ^ 1])

    def test_timeout_is_terminal_and_late_worker_cannot_publish(self):
        provider = exchange.ExchangeProvider(self.root, owner="timeout fixture", timeout=.10, poll_seconds=.005)
        with ThreadPoolExecutor() as pool:
            work = pool.submit(provider.generate, self.request)
            record = self.wait_pending()
            job = self.mailbox.job(record["mailbox_id"])
            claim = self.mailbox.claim(job, MODEL)
            result = work.result(timeout=2)
        self.assertEqual(result.outcome, "timeout")
        self.assertLess(result.elapsed_seconds, 1)
        self.assertEqual(self.mailbox.status(job)["status"], "finished")
        self.assertEqual(self.mailbox.list_status(), [])
        with self.assertRaisesRegex(ValueError, "closed"):
            self.mailbox.respond(job, response(record, claim, self.request))
        with self.assertRaisesRegex(ValueError, "closed"):
            self.mailbox.claim(job, MODEL)

    def test_invalid_batch_is_rejected_promptly_and_keeps_exact_costs(self):
        provider = exchange.ExchangeProvider(self.root, owner="invalid fixture", timeout=2, poll_seconds=.005)
        with ThreadPoolExecutor() as pool:
            work = pool.submit(provider.generate, self.request)
            record = self.wait_pending()
            job = self.mailbox.job(record["mailbox_id"])
            claim = self.mailbox.claim(job, MODEL)
            self.mailbox.await_grant(job, record, claim)
            self.mailbox.respond(job, response(record, claim, self.request, "$onehot0(q)"))
            result = work.result(timeout=1)
        self.assertEqual(result.outcome, "invalid_response")
        self.assertEqual(result.candidates, ())
        self.assertEqual((job / "generation/response.raw").read_bytes(), answer("$onehot0(q)"))
        record = json.loads((job / "generation/generation.json").read_bytes())
        self.assertEqual(record["usage"], {"input_tokens": 21, "output_tokens": 5})
        self.assertEqual(record["model_id"], MODEL)

    def test_worker_preserves_local_invalid_cost_and_does_not_retry_uncertain_publish(self):
        job, _ = self.mailbox.create(self.request, "worker fixture", 30)
        calls = []
        local_dir = self.root / "worker"

        def remote(_, action, mailbox_id, *, model=None, payload=None):
            calls.append(action)
            self.assertEqual(mailbox_id, job.name)
            if action == "status":
                return json_bytes(self.mailbox.status(job))
            if action == "request":
                return self.mailbox.request(job, self.mailbox.pending(job)).payload
            if action == "claim":
                claim = self.mailbox.claim(job, model)
                return json_bytes(self.mailbox.grant(job, claim, 25))
            self.mailbox.respond(job, payload)
            raise subprocess.TimeoutExpired("ssh", 0.2)

        native_stdout = answer("$onehot0(q)", metadata=False)

        def generate(request):
            native = local_dir / "model-native"
            native.mkdir()
            (native / "completion.json").write_bytes(json_bytes({
                "requested_model": MODEL, "completed_turn": True, "usage": {"input_tokens": 88},
            }))
            (native / "last-message.json").write_bytes(native_stdout)
            return GenerationResult(
                request, b"", "codex-cli", 0.03, "backend_error", stderr=b"grammar error", returncode=1,
            )

        with patch("civ.exchange.remote_action", side_effect=remote), \
                patch("civ.exchange.CommandProvider") as backend:
            backend.return_value.generate.side_effect = generate
            with self.assertRaises(subprocess.TimeoutExpired):
                exchange.serve_one(object(), job.name, local_dir, MODEL, 1)
            self.assertEqual(backend.return_value.generate.call_count, 1)
        self.assertEqual(calls, ["status", "request", "claim", "publish"])
        self.assertEqual((local_dir / "generation/response.raw").read_bytes(), native_stdout)
        self.assertEqual((local_dir / "generation/stderr.raw").read_bytes(), b"grammar error")
        self.assertEqual((local_dir / "response.json").read_bytes(), (job / "response.json").read_bytes())
        self.assertFalse((local_dir / "receipt.json").exists())
        result = json.loads((job / "response.json").read_bytes())
        self.assertEqual(result["outcome"], "invalid_response")
        self.assertEqual(result["usage"], {"input_tokens": 88})

    def test_failed_claim_acknowledgement_does_not_invoke_model(self):
        job, _ = self.mailbox.create(self.request, "uncertain claim", 3)
        calls = []

        def remote(_, action, mailbox_id, *, model=None, payload=None):
            calls.append(action)
            if action == "status":
                return json_bytes(self.mailbox.status(job))
            if action == "request":
                return self.mailbox.request(job, self.mailbox.pending(job)).payload
            self.mailbox.claim(job, model)
            raise subprocess.TimeoutExpired("ssh", .2)

        with patch("civ.exchange.remote_action", side_effect=remote), \
                patch("civ.exchange.CommandProvider") as backend:
            with self.assertRaises(subprocess.TimeoutExpired):
                exchange.serve_one(object(), job.name, self.root / "local", MODEL, 1)
            backend.assert_not_called()
        self.assertEqual(calls, ["status", "request", "claim"])
        self.assertEqual(self.mailbox.status(job)["status"], "claimed")

    def test_worker_caps_model_budget_and_refuses_near_deadline(self):
        for remaining in (14, 4):
            with self.subTest(remaining=remaining):
                job, _ = self.mailbox.create(self.request, "budget fixture", 30)

                def remote(_, action, mailbox_id, *, model=None, payload=None):
                    if action == "status":
                        return json_bytes(self.mailbox.status(job))
                    if action == "request":
                        return self.mailbox.request(job, self.mailbox.pending(job)).payload
                    if action == "claim":
                        claim = self.mailbox.claim(job, model)
                        return json_bytes(self.mailbox.grant(job, claim, remaining))
                    return json_bytes(self.mailbox.respond(job, payload))

                with patch("civ.exchange.remote_action", side_effect=remote), \
                        patch("civ.exchange.CommandProvider") as factory, \
                        patch("civ.exchange.provider_command") as command:
                    factory.return_value.generate.return_value = GenerationResult(
                        self.request, answer("q == 0"), "codex-cli", .01, "generated",
                        model_id=MODEL, usage=(("input_tokens", 21), ("output_tokens", 5)), returncode=0,
                    )
                    output = self.root / str(remaining)
                    receipt = exchange.serve_one(object(), job.name, output, MODEL, 120)
                budget = json.loads((output / "budget.json").read_bytes())
                self.assertEqual(budget["remaining_server_seconds"], remaining)
                self.assertGreaterEqual(budget["claim_rtt_seconds"], 0)
                if remaining == 14:
                    self.assertEqual(receipt["model_calls"], 1)
                    self.assertLessEqual(command.call_args.args[2], 6)
                    self.assertLessEqual(factory.call_args.kwargs["timeout"], 9)
                else:
                    self.assertEqual(receipt["outcome"], "timeout")
                    self.assertEqual(receipt["model_calls"], 0)
                    factory.assert_not_called()

    def test_publication_receipt_is_not_admission_at_controller_deadline(self):
        real_read = exchange.read_bounded
        receive_started = threading.Event()
        release_receiver = threading.Event()

        def delayed_read(path, limit):
            data = real_read(path, limit)
            if path.name == "response.json":
                receive_started.set()
                if not release_receiver.wait(2):
                    raise RuntimeError("test barrier did not release receiver")
            return data

        provider = exchange.ExchangeProvider(self.root, owner="publication race", timeout=.35, poll_seconds=.005)
        with patch("civ.exchange.read_bounded", side_effect=delayed_read), ThreadPoolExecutor() as pool:
            started = time.monotonic()
            work = pool.submit(provider.generate, self.request)
            record = self.wait_pending()
            job = self.mailbox.job(record["mailbox_id"])
            claim = self.mailbox.claim(job, MODEL)
            self.mailbox.await_grant(job, record, claim)
            raw = response(record, claim, self.request)
            receipt = self.mailbox.respond(job, raw)
            self.assertEqual(receipt["response_sha256"], digest(raw))
            try:
                self.assertTrue(receive_started.wait(1))
                time.sleep(max(0, started + .40 - time.monotonic()))
            finally:
                release_receiver.set()
                result = work.result(timeout=2)
        self.assertEqual(result.outcome, "timeout")
        self.assertEqual(self.mailbox.status(job)["outcome"], "timeout")
        self.assertEqual((job / "response.json").read_bytes(), raw)

    def test_repeated_status_invocations_get_distinct_journals(self):
        output = self.root / "status"
        first = exchange.invocation_journal(output)
        saved = first / "ssh-001.stdout"
        saved.write_bytes(b"original")
        second = exchange.invocation_journal(output)
        self.assertNotEqual(second, first)
        self.assertEqual(second.parent, first.parent)
        self.assertEqual(saved.read_bytes(), b"original")

    def test_backend_exception_retains_prelaunch_budget_and_attempt(self):
        job, record = self.mailbox.create(self.request, "interrupted model fixture", 30)
        local_dir = self.root / "local"
        calls = []

        def remote(_, action, mailbox_id, *, model=None, payload=None):
            calls.append(action)
            if action == "status":
                return json_bytes(self.mailbox.status(job))
            if action == "request":
                return self.mailbox.request(job, record).payload
            if action == "claim":
                return json_bytes(self.mailbox.grant(job, self.mailbox.claim(job, model), 25))
            self.fail("A worker exception should leave publication untouched")

        def interrupted(_):
            budget = json.loads((local_dir / "budget.json").read_bytes())
            launch = json.loads((local_dir / "command-launch.json").read_bytes())
            self.assertEqual(budget["effective_model_timeout_seconds"], 1)
            self.assertEqual(launch["command_launch_attempts"], 1)
            self.assertEqual(launch["request_sha256"], record["request_sha256"])
            raise RuntimeError("simulated interruption")

        with patch("civ.exchange.remote_action", side_effect=remote), \
                patch("civ.exchange.CommandProvider") as backend:
            backend.return_value.generate.side_effect = interrupted
            with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
                exchange.serve_one(object(), job.name, local_dir, MODEL, 1)
        self.assertEqual(calls, ["status", "request", "claim"])
        self.assertFalse((job / "response.json").exists())
        self.assertFalse((local_dir / "generation/generation.json").exists())
