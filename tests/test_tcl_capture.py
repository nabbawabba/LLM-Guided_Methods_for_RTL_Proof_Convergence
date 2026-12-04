import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which('tclsh'), 'tclsh is required for capture regression')
class TclCaptureTests(unittest.TestCase):
    def test_wrapper_calls_global_prover_and_encodes_trace_metadata(self):
        support = Path(__file__).resolve().parents[1] / 'support/civ.tcl'
        code = '''
proc set_proofgrid_max_jobs {n} {}
proc set_proofgrid_max_local_jobs {n} {}
proc prove {args} {return time_limit}
proc get_property_info {target} {
    return [dict create status undetermined trace_id {1 2} trace_length 4]
}
source {%s}
civ::prove top.P initialized -time_limit 1s
civ::emit [dict create event diagnostic message "line1\\nline2\\t\\\"quoted\\\""]
''' % support
        with tempfile.TemporaryDirectory() as root:
            result = subprocess.run(['tclsh'], input=code, text=True, cwd=root, capture_output=True)
            self.assertEqual(result.stderr, '')
            records = [json.loads(s) for s in (Path(root) / 'events.jsonl').read_text().splitlines()]
            self.assertEqual(records[0]['raw_reason'], 'time_limit')
            self.assertEqual(records[0]['status'], 'undetermined')
            self.assertEqual(records[0]['trace_id'], '1 2')
            self.assertEqual(records[1]['message'], 'line1\nline2\t"quoted"')


if __name__ == '__main__': unittest.main()
