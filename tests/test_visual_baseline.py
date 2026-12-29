"""Exercise visual baseline recording and renderer-identity comparison."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def png(width, height, extra=b''):
    header = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR' + header + b'\x00\x00\x00\x00' + extra


class VisualBaselineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-visual-')
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.manifest = self.dir / 'baseline.json'
        self.candidate = self.dir / 'candidate'
        self.renderer = self.dir / 'renderer.json'
        self.candidate.mkdir()
        self.renderer.write_text(json.dumps({
            'name': 'playwright-chromium', 'version': '1.50.0', 'platform': 'win32',
            'viewport': '1280x720', 'fonts': 'Segoe UI', 'theme': 'dark', 'device_scale_factor': 1,
        }), encoding='utf-8')
        (self.dir / 'alias.png').write_bytes(png(1280, 720, b'alias'))
        (self.dir / 'queue.png').write_bytes(png(1280, 720, b'queue'))
        (self.candidate / 'alias.png').write_bytes(png(1280, 720, b'alias'))
        (self.candidate / 'queue.png').write_bytes(png(1280, 720, b'queue'))

    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.visual_baseline', *args],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)

    def record(self):
        return self.run_cli('record', '--manifest', str(self.manifest), '--renderer', str(self.renderer),
                            '--state-dir', str(self.dir), '--state', 'alias=alias.png',
                            '--state', 'queue=queue.png')

    def compare(self, *extra):
        return self.run_cli('compare', '--baseline', str(self.manifest), '--candidate-dir',
                            str(self.candidate), '--renderer', str(self.renderer), *extra)

    def test_record_then_compare_identical_renderer_and_images(self):
        result = self.record()
        self.assertEqual(0, result.returncode, result.stderr)
        manifest = json.loads(self.manifest.read_text(encoding='utf-8'))
        self.assertEqual('orchestra.visual-baseline.v1', manifest['schema'])
        self.assertEqual(1280, manifest['states'][0]['width'])
        self.assertEqual(720, manifest['states'][0]['height'])
        result = self.compare()
        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual('orchestra.visual-baseline-report.v1', report['schema'])
        self.assertTrue(report['matches'])
        self.assertEqual(['match', 'match'], [row['status'] for row in report['states']])

    def test_changed_missing_image_or_renderer_is_distinct(self):
        self.assertEqual(0, self.record().returncode)
        (self.candidate / 'alias.png').write_bytes(png(1280, 720, b'changed'))
        (self.candidate / 'queue.png').unlink()
        result = self.compare()
        self.assertEqual(1, result.returncode, result.stderr)
        self.assertEqual(['differs', 'missing'], [row['status'] for row in json.loads(result.stdout)['states']])
        (self.candidate / 'alias.png').write_bytes(png(1280, 720, b'alias'))
        (self.candidate / 'queue.png').write_bytes(png(1280, 720, b'queue'))
        self.renderer.write_text(json.dumps({**json.loads(self.renderer.read_text()), 'version': '1.51.0'}),
                                 encoding='utf-8')
        result = self.compare()
        self.assertEqual(2, result.returncode)
        self.assertEqual('', result.stdout)
        self.assertIn('renderer', result.stderr)

    def test_rejects_unreadable_baseline_or_malformed_manifest(self):
        base = {'schema': 'orchestra.visual-baseline.v1', 'renderer': json.loads(self.renderer.read_text()),
                'states': [{'id': 'alias', 'file': 'alias.png', 'sha256': '0' * 64, 'width': 1280, 'height': 720}]}
        cases = [base, {**base, 'schema': 'wrong'}, {**base, 'states': []},
                 {**base, 'states': [base['states'][0], base['states'][0]]}]
        for payload in cases:
            with self.subTest(payload=payload):
                self.manifest.write_text(json.dumps(payload), encoding='utf-8')
                result = self.compare()
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertEqual('', result.stdout)
        self.assertEqual(2, self.run_cli('record', '--manifest', str(self.manifest), '--renderer',
                                         str(self.renderer), '--state-dir', str(self.dir),
                                         '--state', 'alias=../alias.png').returncode)


if __name__ == '__main__':
    unittest.main()
