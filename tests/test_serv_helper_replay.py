import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from civ.generation import digest, json_bytes
from civ.helper_flow import Flow
from civ.serv_helper import ADAPTER, ASSUMPTIONS, REPLAY_MODE, TARGETS
from civ.serv_helper_replay import read_prior, replay_prior, verify_same_model


class ServHelperReplayTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.prior = self.root / "prior"
        archive = self.prior / "generation"
        archive.mkdir(parents=True)
        self.case = {
            "adapter": ADAPTER, "target": TARGETS["rd"],
            "original_targets": list(TARGETS.values()), "original_assumptions": list(ASSUMPTIONS),
            "source_sha256": "source", "environment_sha256": "environment",
            "prepared_case_sha256": "case", "prepared_manifest_sha256": "manifest",
        }
        context = {"case": self.case}
        context_hash = digest(json_bytes(context))
        candidate = {"id": "h_admitted", "expression": "wrapper.q", "rationale": "explanation",
                     "signals": ["wrapper.q"]}
        excluded = dict(candidate, id="h_pending")
        self.request = json_bytes({"context": {"target": TARGETS["rd"], "context_sha256": context_hash}})
        self.response = json_bytes({"candidates": [candidate, excluded]})
        (archive / "request.json").write_bytes(self.request)
        (archive / "response.raw").write_bytes(self.response)
        (archive / "generation.json").write_bytes(json_bytes({
            "outcome": "generated", "request_sha256": digest(self.request),
            "response_sha256": digest(self.response),
        }))
        self.state = {"stage": "finished", "mode": "normal", "context": context,
                      "context_sha256": context_hash, "jasper_version": "2024.12p002",
                      "admitted_helpers": [{"candidate": candidate, "context_sha256": context_hash,
                                            "run_id": "old-proved"}],
                      "attempts": [{"round": 1, "response_origin": "model", "generation": str(archive),
                                    "helpers": [{"id": candidate["id"], "expression": candidate["expression"],
                                                 "run_id": "old-proved", "verdict": "proven"}]}]}
        self.state_bytes = json_bytes(self.state)
        (self.prior / "state.json").write_bytes(self.state_bytes)

    def test_archived_response_hash_and_candidate_admission_are_required(self):
        with patch("civ.serv_helper_replay.serv_helper.check_prepared"):
            _, _, candidates, _ = read_prior(self.prior)
            self.assertEqual([candidate.id for candidate in candidates], ["h_admitted"])
            (self.prior / "generation/response.raw").write_bytes(self.response + b" ")
            with self.assertRaisesRegex(ValueError, "does not bind"):
                read_prior(self.prior)

    def test_regenerated_source_reset_manifest_and_environment_must_match(self):
        verify_same_model(self.case, self.case)
        for field in ("source_sha256", "environment_sha256", "prepared_case_sha256"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "exactly match"):
                verify_same_model(self.case, dict(self.case, **{field: "changed"}))

    def test_only_one_final_query_and_explicit_scope(self):
        flow = Flow(self.root / "new")
        proof = {"event": "property", "query_kind": "independent_recheck", "property": "h_admitted",
                 "status": "proven", "validity_status": "proven", "raw_reason": "proven",
                 "sst": "0", "helper": "0", "target_bound": "0"}
        selection = {"event": "selected_helper", "property": "h_admitted"}
        target = dict(proof, query_kind="initialized_with_helpers", property=TARGETS["rd"])
        run = {"outcome": "completed", "returncode": 0, "events": [proof, selection, target]}
        with patch("civ.serv_helper_replay.serv_helper.check_prepared"), \
                patch.object(flow, "prepare_serv_context", return_value={"case": self.case}), \
                patch.object(flow, "query", return_value=run) as query:
            state = replay_prior(flow, self.prior, "/pinned-clone")
        self.assertEqual(query.call_count, 1)
        self.assertEqual(query.call_args.args[0], "final")
        self.assertEqual([item.id for item in query.call_args.args[1]], ["h_admitted"])
        status = flow.public_status(state)
        self.assertEqual(status["mode"], REPLAY_MODE)
        self.assertEqual(status["target_statuses"], {TARGETS["rd"]: "proven", TARGETS["pc"]: "unattempted"})
        self.assertFalse(status["whole_case_proved"])
        self.assertIsNone(status["initial_verdict"])
        self.assertEqual(state["context"]["continuation"]["generation_calls"], 0)
        self.assertEqual((flow.job / "origin/response-1.raw").read_bytes(), self.response)
        self.assertEqual((self.prior / "state.json").read_bytes(), self.state_bytes)
        self.assertEqual(
            json.loads((flow.job / "state.json").read_bytes())["context"]["continuation"]["prior_state_sha256"],
            digest(self.state_bytes),
        )
