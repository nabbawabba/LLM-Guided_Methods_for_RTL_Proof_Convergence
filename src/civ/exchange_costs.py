"""Account for recorded local exchange command attempts, including incomplete ones."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from .claude_provider import BACKEND_ID as CLAUDE_BACKEND, completion_usage
from .model_costs import check_request, inside, read_object, reported_completion


BOUND_NATIVE_FIELDS = ('backend_id', 'requested_model', 'session_id', 'session_mode')


def native_usage(native, model):
    """Read reported counts from whichever backend actually ran the turn."""
    invocation = read_object(inside(native / 'invocation.json', native))
    if invocation.get('requested_model') != model:
        raise ValueError('Native model invocation differs from claim')
    if invocation.get('backend_id') == CLAUDE_BACKEND:
        completion = read_object(inside(native / 'completion.json', native))
        # One archive, one turn: counting stops if the completed turn does not
        # belong to the recorded invocation.
        for field in BOUND_NATIVE_FIELDS:
            if field not in invocation or invocation[field] != completion.get(field):
                raise ValueError(f'Completed turn {field} differs from its native invocation')
        # Completions recorded before task binding simply omit the field.
        if 'task' in completion and completion['task'] != invocation.get('task'):
            raise ValueError('Completed turn task differs from its native invocation')
        usage, detail = completion_usage(completion)
        return invocation['backend_id'], usage, detail
    return invocation.get('backend_id'), reported_completion(native), None


def inspect_worker(directory):
    directory = Path(directory).resolve(strict=True)
    row = {
        'directory': str(directory), 'command_launch_attempts': None,
        'completed_turn': False, 'requested_model': None, 'request_sha256': None,
        'command_elapsed_seconds': None, 'backend_id': None, 'usage': {},
        'usage_detail': None, 'errors': {}, 'publication_verified': False,
    }
    try:
        launch = read_object(inside(directory / 'command-launch.json', directory))
        pending = read_object(inside(directory / 'pending.json', directory))
        claim = read_object(inside(directory / 'claim.json', directory))
        if type(launch.get('command_launch_attempts')) is not int or launch['command_launch_attempts'] != 1:
            raise ValueError('Expected one recorded command launch attempt')
        expected = launch['request_sha256']
        model = launch['requested_model']
        if (not isinstance(expected, str) or len(expected) != 64 or
                any(c not in '0123456789abcdef' for c in expected) or
                not isinstance(model, str) or not model.strip()):
            raise ValueError('Invalid launch request hash or model')
        if (pending.get('request_sha256') != expected or claim.get('request_sha256') != expected or
                pending.get('mailbox_id') != launch.get('mailbox_id') or
                claim.get('mailbox_id') != launch.get('mailbox_id') or claim.get('model') != model):
            raise ValueError('Launch, claim and pending request disagree')
        row.update(command_launch_attempts=1, requested_model=model, request_sha256=expected,
                   mailbox_id=launch.get('mailbox_id'))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        row['errors']['launch'] = str(exc)
        return row
    try:
        native = inside(directory / 'model-native', directory)
        check_request(native, expected)
        backend_id, usage, detail = native_usage(native, model)
        row.update(backend_id=backend_id, usage=usage, usage_detail=detail, completed_turn=True)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        row['errors']['usage'] = str(exc)
    try:
        evidence = inside(directory / 'generation', directory)
        check_request(evidence, expected)
        generation = read_object(inside(evidence / 'generation.json', evidence))
        if generation.get('request_sha256') != expected:
            raise ValueError('Generation metadata request hash mismatch')
        elapsed = generation['elapsed_seconds']
        if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
            raise ValueError('Invalid command duration')
        row['command_elapsed_seconds'] = elapsed
        row['generation_outcome'] = generation.get('outcome')
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, OverflowError) as exc:
        row['errors']['elapsed'] = str(exc)
    try:
        response = inside(directory / 'response.json', directory).read_bytes()
        envelope = json.loads(response)
        receipt = read_object(inside(directory / 'receipt.json', directory))
        if (not isinstance(envelope, dict) or envelope.get('request_sha256') != expected or
                receipt != {'mailbox_id': row['mailbox_id'],
                            'response_sha256': hashlib.sha256(response).hexdigest()}):
            raise ValueError('Publication receipt or response differs')
        row['publication_verified'] = True
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        row['errors']['publication'] = str(exc)
    return row


def summarize(directories):
    seen = set()
    rows = []
    for value in directories:
        directory = Path(value).resolve(strict=True)
        if directory in seen:
            raise ValueError('Duplicate worker evidence directory')
        seen.add(directory)
        rows.append(inspect_worker(directory))
    return {
        'schema_version': 1,
        'coverage': ('Only supplied worker archives. Launch attempts are not completed model calls; '
                     'publication is not controller acceptance. Token counts and any cost field are '
                     'backend-reported; no price is inferred from tokens.'),
        'recorded_command_launch_attempts': sum(row['command_launch_attempts'] or 0 for row in rows),
        'directories_with_unknown_launch': sum(row['command_launch_attempts'] is None for row in rows),
        'completed_turns': sum(row['completed_turn'] for row in rows),
        'reported_tokens': {key: {
            'reported_subtotal': sum(row['usage'].get(key, 0) for row in rows),
            'directories_with_unknown_usage': sum(key not in row['usage'] for row in rows),
        } for key in ('input_tokens', 'output_tokens')},
        'workers': rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories', nargs='+', type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.directories), indent=2))


if __name__ == '__main__':
    main()
