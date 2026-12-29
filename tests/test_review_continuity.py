"""Exercise the checkout-only continuity advisory against real Git history."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'orchestra.review-checkpoints.v1'


class ReviewContinuityTests(unittest.TestCase):
    def setUp(self):
        scratch = os.environ.get('TMPDIR')
        root = Path(self.enterContext(TemporaryDirectory(dir=scratch)))
        self.repo = root / 'repo'
        self.repo.mkdir()
        self.checkpoints = root / 'checkpoints.json'
        self.git('init', '--quiet')
        self.base = self.commit('base', b'base\n')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True,
                              capture_output=True, timeout=60).stdout

    def commit(self, subject, text):
        (self.repo / 'text.txt').write_bytes(text)
        self.git('-c', 'core.autocrlf=false', 'add', '--', '.')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 '-c', 'commit.gpgsign=false', 'commit', '--quiet', '-m', subject)
        return self.git('rev-parse', 'HEAD').decode('ascii').strip()

    def checkpoint(self, first, history=(), unresolved=(), **overrides):
        data = {'schema': SCHEMA, 'base': self.base, 'first_reviewed': first,
                'checkpoints': [{'revision': revision, 'clean': clean} for revision, clean in history],
                'unresolved_findings': list(unresolved), **overrides}
        self.checkpoints.write_text(json.dumps(data), encoding='utf-8')

    def report(self, *, base=None, env=None):
        result = subprocess.run([sys.executable, '-B', '-m', 'scripts.review_continuity',
                                 '--repo', str(self.repo), '--base', self.base if base is None else base,
                                 '--checkpoints', str(self.checkpoints)], cwd=ROOT, env=env,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_latest_clean_same_base_ancestor_narrows_review_and_keeps_open_findings(self):
        first = self.commit('first review', b'base\nfirst\n')
        latest = self.commit('latest clean review', b'base\nfirst\nlatest\n')
        dirty_review = self.commit('review of dirty worktree', b'base\nfirst\nlatest\ndirty review\n')
        head = self.commit('current candidate', b'base\nfirst\nlatest\ndirty review\nhead\n')
        finding = {'id': 'R-1', 'summary': 'Confirm fallback behavior on Desktop'}
        self.checkpoint(first, [(first, True), (latest, True), (dirty_review, False)], [finding])
        report = self.report()
        self.assertEqual('delta', report['mode'])
        self.assertEqual(self.base, report['base'])
        self.assertEqual(head, report['head'])
        self.assertEqual(latest, report['delta_base'])
        self.assertEqual([finding], report['unresolved_findings'])
        self.assertEqual([{'status': 'M', 'path': 'text.txt'}], report['committed_scope']['rows'])

    def test_growth_is_measured_from_first_review_not_the_moving_delta_base(self):
        asset = self.repo / 'image data.bin'
        asset.write_bytes(b'\x00abc')
        first = self.commit('first review', b'base\nreplace me\n')
        asset.write_bytes(b'\x00abcdef')
        latest = self.commit('later review', b'base\nnew\nmore\n')
        asset.write_bytes(b'\x00abcdefghijkl')
        head = self.commit('candidate', b'base\nnew\nmore\nlast\n')
        before = (self.repo / '.git' / 'index').read_bytes()
        # Uncommitted attributes and changes do not enter committed growth.
        (self.repo / '.gitattributes').write_bytes(b'*.txt -diff\n')
        (self.repo / 'text.txt').write_bytes(b'not committed\n')
        self.checkpoint(first, [(first, True), (latest, True)])
        supplied = self.checkpoints.read_bytes()
        status = self.git('status', '--porcelain=v2')
        # Capture the actual index immediately before reading (status itself may refresh it).
        before = (self.repo / '.git' / 'index').read_bytes()
        report = self.report(env={**os.environ, 'GIT_DIR': str(self.repo / 'not-the-repo')})
        self.assertEqual(latest, report['delta_base'])
        self.assertEqual({'status': 'measured', 'reason': None, 'first_reviewed': first, 'head': head,
                          'text': {'insertions': 3, 'deletions': 1, 'net_lines': 2},
                          'binary': {'changed_paths': 1, 'before_bytes': 4, 'after_bytes': 13, 'net_bytes': 9}},
                         report['growth'])
        self.assertEqual(before, (self.repo / '.git' / 'index').read_bytes())
        self.assertEqual(supplied, self.checkpoints.read_bytes())
        self.assertEqual(status, self.git('status', '--porcelain=v2'))

    def test_growth_is_measured_even_when_all_checkpoints_require_full_review(self):
        first = self.commit('first review', b'base\nfirst\n')
        self.commit('candidate', b'base\nfirst\nhead\n')
        self.checkpoint(first, [(first, False)])
        report = self.report()
        self.assertEqual('full', report['mode'])
        self.assertEqual('measured', report['growth']['status'])
        self.assertEqual(1, report['growth']['text']['net_lines'])
