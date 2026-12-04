import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from civ.model_costs import summarize


class ModelCostsTest(unittest.TestCase):
    def fixture(self, root, usage):
        native = root / 'model-native-01'; native.mkdir()
        evidence = root / 'generation-01'; evidence.mkdir()
        request = b'original request'
        for folder in (native, evidence):
            (folder / 'request.json').write_bytes(request)
        (native / 'invocation.json').write_text(json.dumps({'requested_model': 'explicit-model'}))
        (native / 'events.jsonl').write_text(json.dumps({'type': 'turn.completed', 'usage': usage}) + '\n')
        (evidence / 'generation.json').write_text(json.dumps({'elapsed_seconds': 1.2}))
        (root / 'driver.json').write_text(json.dumps({
            'job_dir': '/remote/job', 'requested_model': 'explicit-model',
            'generation_calls': [{'request_sha256': hashlib.sha256(request).hexdigest(),
                                  'evidence': str(evidence), 'outcome': 'backend_error'}],
        }))

    def test_rejected_candidate_still_counts_completed_model_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); self.fixture(root, {'input_tokens': 10, 'output_tokens': 3})
            summary = summarize([root])
            self.assertEqual(summary['reported_tokens']['input_tokens'],
                             {'reported_subtotal': 10, 'calls_with_unknown_usage': 0})
            self.assertEqual(summary['calls'][0]['outcome'], 'backend_error')
            with self.assertRaises(ValueError): summarize([root, root])

    def test_mismatch_and_invalid_usage_never_become_zero_cost(self):
        for mutation in ('request', 'usage'):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); self.fixture(root, {'input_tokens': True} if mutation == 'usage' else {'input_tokens': 10})
                if mutation == 'request': (root / 'model-native-01/request.json').write_bytes(b'changed')
                summary = summarize([root])
                self.assertEqual(summary['reported_tokens']['input_tokens']['calls_with_unknown_usage'], 1)
                self.assertTrue(summary['calls'][0]['usage_error'])


    def test_blank_native_lines_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root, {'input_tokens': 10})
            log = root / 'model-native-01/events.jsonl'
            log.write_bytes(b'\n  \n' + log.read_bytes() + b'\n')
            self.assertEqual(summarize([root])['calls'][0]['usage'], {'input_tokens': 10})

    def test_invalid_native_object_and_escaping_symlinks_remain_unknown(self):
        for mutation in ('nonobject', 'directory_symlink', 'event_symlink'):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                root = base / 'driver'
                root.mkdir()
                self.fixture(root, {'input_tokens': 10})
                native = root / 'model-native-01'
                log = native / 'events.jsonl'
                if mutation == 'nonobject':
                    log.write_bytes(b'[]\n' + log.read_bytes())
                elif mutation == 'directory_symlink':
                    escaped = base / 'external-native'
                    native.rename(escaped)
                    native.symlink_to(escaped, target_is_directory=True)
                else:
                    escaped = base / 'external-events.jsonl'
                    log.rename(escaped)
                    log.symlink_to(escaped)
                summary = summarize([root])
                self.assertEqual(summary['attempted_calls'], 1)
                self.assertEqual(summary['calls'][0]['usage'], {})
                self.assertTrue(summary['calls'][0]['usage_error'])
                self.assertEqual(summary['reported_tokens']['input_tokens']['calls_with_unknown_usage'], 1)

    def test_missing_generation_metadata_keeps_verified_usage_and_unknown_elapsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root, {'output_tokens': 3})
            (root / 'generation-01/generation.json').unlink()
            row = summarize([root])['calls'][0]
            self.assertEqual(row['usage'], {'output_tokens': 3})
            self.assertIsNone(row['command_elapsed_seconds'])
            self.assertTrue(row['elapsed_error'])

    def test_missing_evidence_row_does_not_hide_other_recorded_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root, {'output_tokens': 3})
            driver_path = root / 'driver.json'
            driver = json.loads(driver_path.read_text())
            driver['generation_calls'].append({'evidence': str(root / 'missing')})
            driver_path.write_text(json.dumps(driver))
            summary = summarize([root])
            self.assertEqual(summary['attempted_calls'], 2)
            self.assertEqual(summary['reported_tokens']['output_tokens'],
                             {'reported_subtotal': 3, 'calls_with_unknown_usage': 1})
            self.assertIsNone(summary['calls'][1]['command_elapsed_seconds'])
            self.assertTrue(summary['calls'][1]['usage_error'])


if __name__ == '__main__': unittest.main()
