import hashlib
import json
from pathlib import Path, PurePosixPath
import tempfile
import unittest
from unittest.mock import patch

from civ.generation import GenerationRequest, FixtureProvider
from civ.remote import SSHWorkspace, drive, within


class FakeRemote:
    host = 'eda-1'
    repository = PurePosixPath('/work/repo')
    jobs = PurePosixPath('/work/artifacts/helper-flows')

    def __init__(self, mismatch=False):
        self.request = GenerationRequest.create(instructions='Generate candidates', context={
            k: {} for k in ('sources', 'target', 'environment', 'clock', 'reset', 'trace')})
        self.mismatch = mismatch
        self.calls = []

    def module(self, action, job, *args):
        self.calls.append((action, args))
        if action == 'resume':
            return {'job_dir': str(job), 'request_path': None, 'status': 'finished', 'verdict': 'proven'}
        return {'job_dir': str(job), 'request_path': str(job / 'request-1.json'), 'round': 1,
                'status': 'awaiting_response',
                'request_sha256': 'wrong' if self.mismatch else hashlib.sha256(self.request.payload).hexdigest()}

    def read(self, path, job):
        return self.request.payload

    def create(self, path, data, job):
        self.response = json.loads(data)


class RemoteTests(unittest.TestCase):
    def test_running_status_is_not_terminal(self):
        remote = FakeRemote()
        remote.module = lambda *args: {'status': 'running', 'request_path': None}
        with tempfile.TemporaryDirectory() as tmp, patch('civ.remote.CommandProvider') as provider:
            result = drive(remote, 'case.json', Path(tmp) / 'out', 'model', resume_job='/work/artifacts/helper-flows/job')
            self.assertEqual(result['driver_outcome'], 'remote_in_progress_or_blocked')
            provider.assert_not_called()

    def test_no_path_escape_or_unapproved_host(self):
        with self.assertRaises(ValueError): within('/work/jobs/../secrets', '/work/jobs')
        with self.assertRaises(ValueError): within('/elsewhere', '/work/jobs')
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError): SSHWorkspace('other-host', '/work', '/work/repo', tmp)

    def test_request_hash_mismatch_stops_before_generation(self):
        with tempfile.TemporaryDirectory() as tmp, patch('civ.remote.CommandProvider') as provider:
            with self.assertRaises(ValueError):
                drive(FakeRemote(True), 'case.json', Path(tmp) / 'out', 'model')
            provider.assert_not_called()

    def test_request_bound_response_then_resume(self):
        remote = FakeRemote()
        provider = FixtureProvider(b'{"candidates":[]}')
        with tempfile.TemporaryDirectory() as tmp, patch('civ.remote.CommandProvider', return_value=provider):
            result = drive(remote, 'case.json', Path(tmp) / 'out', 'test-model', diagnostic=True)
            self.assertEqual(result['final_status']['verdict'], 'proven')
            self.assertEqual(len(result['generation_calls']), 1)
            self.assertEqual(remote.response, {'candidates': []})
            self.assertIn('--request-sha256', remote.calls[-1][1])
            self.assertTrue((Path(tmp) / 'out/generation-01/request.json').exists())


if __name__ == '__main__': unittest.main()
