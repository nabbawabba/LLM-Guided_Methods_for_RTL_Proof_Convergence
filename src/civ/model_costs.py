"""Summarize actual local model calls, including rejected candidate batches."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def reported_completion(native):
    completed = []
    with inside(native / 'events.jsonl', native).open('rb') as log:
        for line in log:
            if not line.strip():
                continue
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError('Invalid native model event')
            if event.get('type') == 'turn.completed':
                if completed:
                    raise ValueError('Expected exactly one recorded completed model turn')
                completed.append(event)
    if len(completed) != 1:
        raise ValueError('Expected exactly one recorded completed model turn')
    usage = completed[0].get('usage', {})
    if not isinstance(usage, dict):
        raise ValueError('Invalid reported usage')
    selected = {key: usage[key] for key in ('input_tokens', 'output_tokens') if key in usage}
    if any(type(value) is not int or value < 0 for value in selected.values()):
        raise ValueError('Invalid token count')
    return selected


def inside(path, directory):
    resolved = path.resolve(strict=True)
    if resolved == directory or not resolved.is_relative_to(directory):
        raise ValueError(f'Evidence is outside its expected directory: {path}')
    return resolved


def read_object(path):
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError(f'Expected a JSON object: {path}')
    return value


def check_request(directory, expected):
    request = inside(directory / 'request.json', directory)
    if hashlib.sha256(request.read_bytes()).hexdigest() != expected:
        raise ValueError('Recorded model request hash mismatch')


def summarize_call(directory, driver, index, call):
    native_path = directory / ('model-native-%02d' % index)
    call = call if isinstance(call, dict) else {}
    entry = {
        'driver_directory': str(directory), 'native_directory': str(native_path),
        'job_dir': driver.get('job_dir'), 'requested_model': driver.get('requested_model'),
        'request_sha256': call.get('request_sha256'), 'outcome': call.get('outcome'),
        'command_elapsed_seconds': None, 'elapsed_error': None, 'usage': {}, 'usage_error': None,
    }
    expected = entry['request_sha256']
    try:
        evidence = inside(Path(call['evidence']), directory)
        check_request(evidence, expected)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        entry.update(usage_error=str(exc), elapsed_error=str(exc))
        return entry
    try:
        generation = read_object(inside(evidence / 'generation.json', evidence))
        if generation.get('request_sha256', expected) != expected:
            raise ValueError('Generation metadata request hash mismatch')
        elapsed = generation['elapsed_seconds']
        if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
            raise ValueError('Invalid generation elapsed time')
        entry['command_elapsed_seconds'] = elapsed
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, OverflowError) as exc:
        entry['elapsed_error'] = str(exc)
    try:
        native = inside(native_path, directory)
        check_request(native, expected)
        invocation = read_object(inside(native / 'invocation.json', native))
        if not isinstance(entry['requested_model'], str) or invocation['requested_model'] != entry['requested_model']:
            raise ValueError('Requested model identity mismatch')
        entry['usage'] = reported_completion(native)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        entry['usage_error'] = str(exc)
    return entry


def summarize(directories):
    calls = []
    seen = set()
    for directory in directories:
        directory = Path(directory).resolve(strict=True)
        if directory in seen:
            raise ValueError('Duplicate driver evidence directory')
        seen.add(directory)
        driver = read_object(inside(directory / 'driver.json', directory))
        recorded = driver.get('generation_calls')
        if not isinstance(recorded, list):
            raise ValueError(f'Expected a generation_calls list: {directory}')
        calls.extend(summarize_call(directory, driver, index, call)
                     for index, call in enumerate(recorded, 1))
    totals = {}
    for key in ('input_tokens', 'output_tokens'):
        totals[key] = {
            'reported_subtotal': sum(call['usage'].get(key, 0) for call in calls),
            'calls_with_unknown_usage': sum(key not in call['usage'] for call in calls),
        }
    return {
        'schema_version': 1, 'evidence_directories': sorted(map(str, seen)),
        'coverage': 'Only calls recorded in the supplied driver directories; no inferred usage or dollar cost.',
        'attempted_calls': len(calls), 'reported_tokens': totals, 'calls': calls,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories', nargs='+', type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.directories), indent=2))


if __name__ == '__main__':
    main()
