"""Local model / remote proof transport for the bounded helper request-resume flow.

The remote server owns proof state and the five-run gate. This driver never
retries a mutating remote action after an uncertain SSH failure.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys
import time
import uuid

from .codex_provider import read_request
from .generation import CommandProvider


def within(path, root):
    path, root = PurePosixPath(path), PurePosixPath(root)
    if not path.is_absolute() or '..' in path.parts or not path.is_relative_to(root):
        raise ValueError('Remote path is outside its authorized root')
    return path


class SSHWorkspace:
    def __init__(self, host, workspace, repository, journal, timeout=300):
        if not re.fullmatch(r'eda-[1-4]', host):
            raise ValueError('Only the four authorized EDA SSH aliases are supported')
        self.host = host
        self.workspace = within(workspace, workspace)
        self.repository = within(repository, self.workspace)
        self.jobs = self.workspace / 'artifacts/helper-flows'
        self.journal = Path(journal)
        self.journal.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.sequence = 0

    def call(self, argv, payload=None, accepted_codes=(0,)):
        self.sequence += 1
        stem = self.journal / ('ssh-%03d' % self.sequence)
        command = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
                   self.host, shlex.join(argv)]
        stem.with_suffix('.command.json').write_text(json.dumps(command) + '\n')
        # stdout/stderr are archived even when a connection is interrupted.
        with stem.with_suffix('.stdout').open('wb') as out, stem.with_suffix('.stderr').open('wb') as err:
            result = subprocess.run(command, input=payload, stdout=out, stderr=err,
                                    timeout=self.timeout, check=False)
        if result.returncode not in accepted_codes:
            raise RuntimeError('SSH action failed; remote completion is uncertain. See %s' % stem)
        return stem.with_suffix('.stdout').read_bytes()

    def module(self, action, job, *args):
        if action not in {'start', 'resume', 'status'}:
            raise ValueError('Unsupported helper-flow action')
        job = within(job, self.jobs)
        output = self.call(['env', 'PYTHONPATH=' + str(self.repository / 'src'),
                            'python3', '-m', 'civ.helper_flow', action, '--job', str(job), *args], accepted_codes=(0, 1))
        response = json.loads(output)
        if not isinstance(response, dict) or response.get('job_dir') != str(job):
            raise ValueError('Remote status has an unexpected job identity')
        return response

    def read(self, path, job):
        path = within(path, within(job, self.jobs))
        return self.call(['python3', '-c',
                          'from pathlib import Path; import sys; sys.stdout.buffer.write(Path(sys.argv[1]).read_bytes())',
                          str(path)])

    def create(self, path, data, job):
        path = within(path, within(job, self.jobs))
        code = ('import os,sys; p=sys.argv[1]; '
                'fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600); '
                'f=os.fdopen(fd,"wb"); f.write(sys.stdin.buffer.read()); f.flush(); os.fsync(f.fileno()); f.close()')
        self.call(['python3', '-c', code, str(path)], data)


def provider_command(model, artifact_dir, timeout, executable):
    source_root = str(Path(__file__).resolve().parents[1])
    bootstrap = ('import sys; sys.path.insert(0,sys.argv.pop(1)); '
                 'from civ.codex_provider import main; raise SystemExit(main())')
    return [sys.executable, '-c', bootstrap, source_root, '--model', model,
            '--artifact-dir', str(Path(artifact_dir).resolve()), '--timeout', str(timeout),
            '--codex', executable]


def drive(remote, case, directory, model, executable='codex', generation_timeout=120,
          diagnostic=False, resume_job=None, max_calls=2):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    case_path = PurePosixPath(case)
    if case_path.is_absolute() or '..' in case_path.parts:
        raise ValueError('Case must be a relative path within the configured repository')
    job = within(resume_job, remote.jobs) if resume_job else remote.jobs / uuid.uuid4().hex
    record = {'job_dir': str(job), 'host': remote.host, 'repository': str(remote.repository),
              'requested_model': model,
              'start_case_requested': None if resume_job else case,
              'diagnostic_requested': None if resume_job else diagnostic,
              'generation_calls': [], 'statuses': [], 'started_unix': time.time()}

    def save():
        (directory / 'driver.json').write_text(json.dumps(record, indent=2) + '\n')

    save()
    try:
        if resume_job:
            status = remote.module('status', job)
        else:
            args = ['--case', str(remote.repository / case_path)]
            if diagnostic:
                args.append('--diagnostic')
            status = remote.module('start', job, *args)
        while True:
            record['statuses'].append(status)
            record['remote_mode'] = status.get('mode')
            record['remote_context_sha256'] = status.get('context_sha256')
            save()
            if not status.get('request_path'):
                if status.get('status') != 'finished':
                    record['driver_outcome'] = 'remote_in_progress_or_blocked'
                elif status.get('verdict') == 'error':
                    record['driver_outcome'] = 'remote_error'
                break
            if status.get('status') != 'awaiting_response':
                raise ValueError('Remote request is not awaiting a response')
            if len(record['generation_calls']) >= max_calls:
                record['driver_outcome'] = 'generation_budget_exhausted'
                break
            raw = remote.read(status['request_path'], job)
            actual_hash = hashlib.sha256(raw).hexdigest()
            if actual_hash != status.get('request_sha256'):
                raise ValueError('Request changed between status and retrieval')
            request = read_request(raw)
            number = len(record['generation_calls']) + 1
            native_dir = directory / ('model-native-%02d' % number)
            provider = CommandProvider(
                provider_command(model, native_dir, generation_timeout, executable),
                backend_id='codex-cli', timeout=generation_timeout + 20,
            )
            generation = provider.generate(request)
            evidence = directory / ('generation-%02d' % number)
            generation.write_evidence(evidence)
            record['generation_calls'].append({'round': status.get('round'),
                'request_sha256': actual_hash, 'outcome': generation.outcome,
                'evidence': str(evidence), 'usage': dict(generation.usage),
                'model_id': generation.model_id})
            save()
            if generation.outcome != 'generated':
                record['driver_outcome'] = 'generation_failed'
                break
            response = job / ('model-response-%02d-%s.json' % (number, uuid.uuid4().hex[:8]))
            remote.create(response, generation.stdout, job)
            status = remote.module('resume', job, '--response', str(response),
                                   '--request-sha256', actual_hash,
                                   '--response-origin', 'codex-cli:' + model)
        record['final_status'] = status
        record.setdefault('driver_outcome', 'remote_terminal')
    except Exception as exc:
        record['driver_outcome'] = 'transport_or_backend_error'
        record['error'] = str(exc)
        save()
        raise
    finally:
        record['elapsed_seconds'] = time.time() - record['started_unix']
        save()
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='eda-1')
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--repository', required=True)
    parser.add_argument('--case', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--codex', default='codex')
    parser.add_argument('--diagnostic', action='store_true')
    parser.add_argument('--resume-job', help='Resume the authoritative stored job; --case and --diagnostic apply only to new jobs')
    parser.add_argument('--generation-timeout', type=float, default=120)
    args = parser.parse_args()
    # SSH logs live beside the new driver output so output remains exclusive.
    journal = args.output.with_name(args.output.name + '-ssh')
    remote = SSHWorkspace(args.host, args.workspace, args.repository, journal)
    result = drive(remote, args.case, args.output, args.model, args.codex,
                   args.generation_timeout, args.diagnostic, args.resume_job)
    print(json.dumps(result))
    return 0 if result['driver_outcome'] == 'remote_terminal' else 1


if __name__ == '__main__':
    raise SystemExit(main())
