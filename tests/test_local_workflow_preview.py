"""Exercise the checkout-only example as a machine-readable preview fixture."""

import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LocalWorkflowPreviewTests(unittest.TestCase):
    def test_feature_emits_only_the_verified_red_green_preview(self):
        result = subprocess.run(
            [sys.executable, '-B', 'examples/local_workflow.py', 'feature', '--preview-json'],
            cwd=ROOT, capture_output=True, timeout=60,
        )
        self.assertEqual(0, result.returncode, result.stderr.decode(errors='replace'))
        self.assertEqual(b'', result.stderr)
        preview = json.loads(result.stdout)
        self.assertEqual('orchestra.check-evidence-preview.v1', preview['schema'])
        self.assertEqual('previewed', preview['status'])
        self.assertIsNone(preview['reason'])
        self.assertEqual(
            [(1, 'test', 'fail', 1, 'stale'), (2, 'test', 'pass', 0, 'matches')],
            [(row['position'], row['kind'], row['reported_verdict'], row['reported_exit_code'],
              row['checkout_status']) for row in preview['records']],
        )
