"""Check that the upstream gap matrix is complete and internally consistent."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / 'docs' / 'upstream-gap-matrix.md'
EXPECTED = {'pstack': 63, 'mstack': 228, 'gstack': 75, 'astack': 43}
# Independently measured from the four non-truncated pinned source trees.
# Hash sorted normalized UTF-8 identities, one per line with a trailing LF.
PINNED_SKILL_DIGESTS = {
    'pstack': '1fda8d8bdaa386f5acc4bf01c2a95c1e40b3daf61dd848d99db253612492a9bd',
    'mstack': '6b9437928517e2c805ad5a1e6c6bc5dcd8791885bbb74f65bef092db7cdd361b',
    'gstack': 'b47072a9bcd5202414639de4265c65937360d2b44da8624f960759bcf7215cc7',
    'astack': 'e712c17b880176a31c10c4882394b363f5db97c9823f539192e8261a0022a655',
}
DISPOSITIONS = {'implemented', 'missing-fit', 'rejected', 'out-of-scope'}
LOCAL_ANCHOR = re.compile(
    r'(?<![\w./-])(?:dashboard|docs|engine|evidence|examples|scripts|tests)/[\w./-]+\.[A-Za-z0-9]+'
)


def parse_matrix():
    text = MATRIX.read_text(encoding='utf-8')
    repo = None
    rows = {}
    totals = {}
    for line in text.splitlines():
        if line.startswith('### '):
            for name in EXPECTED:
                if line.startswith(f'### {name} '):
                    repo = name
        if line.startswith('| ') and repo and line.startswith('| `'):
            columns = [column.strip() for column in line.strip('|').split('|')]
            if len(columns) == 3 and columns[1].startswith('**') and columns[1].endswith('**'):
                rows.setdefault(repo, []).append((columns[0].strip('`'), columns[1].strip('*'), columns[2]))
        if line.startswith('| ') and any(line.startswith(f'| {name} |') for name in EXPECTED):
            columns = [column.strip() for column in line.strip('|').split('|')]
            if len(columns) == 6 and columns[1].isdigit():
                totals[columns[0]] = {
                    'total': int(columns[1]), 'implemented': int(columns[2]),
                    'missing-fit': int(columns[3]), 'rejected': int(columns[4]),
                    'out-of-scope': int(columns[5]),
                }
    return rows, totals


def parse_mechanisms():
    section = MATRIX.read_text(encoding='utf-8').split('## Mechanisms beyond skill files\n', 1)[1]
    return [tuple(column.strip() for column in line.strip('|').split('|'))
            for line in section.split('\n## ', 1)[0].splitlines()
            if any(line.startswith(f'| {repo} ') for repo in EXPECTED)]


class UpstreamGapMatrixTests(unittest.TestCase):
    def test_pinned_skill_identities_match_independent_source_inventory(self):
        rows, _ = parse_matrix()
        self.assertEqual(rows.keys(), PINNED_SKILL_DIGESTS.keys())
        for repo, items in rows.items():
            names = sorted(name for name, _, _ in items)
            with self.subTest(repo=repo):
                self.assertEqual(len(names), len(set(names)))
                self.assertEqual(sha256(('\n'.join(names) + '\n').encode()).hexdigest(), PINNED_SKILL_DIGESTS[repo])

    def test_substantive_non_skill_mechanisms_have_a_disposition_and_anchor(self):
        rows = parse_mechanisms()
        names = [row[0] for row in rows]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(EXPECTED), {name.split()[0] for name in names})
        for name, disposition, detail in rows:
            with self.subTest(name=name):
                self.assertIn(disposition.strip('*'), DISPOSITIONS)
                self.assertTrue(detail)
                self.assertNotIn('TBD', detail)
        reviewed_sources = ('tools/record_results.py', 'src/astack/spec-drift.ts', 'docs/test-impact.md',
                            'pstack/skills/poteto-mode/playbooks/shipping.md')
        for source in reviewed_sources:
            self.assertTrue(any(f'`{source}`' in name for name in names), source)

    def test_every_pinned_skill_has_one_disposition_and_reason(self):
        rows, totals = parse_matrix()
        self.assertEqual(EXPECTED, {name: len(items) for name, items in rows.items()})
        for repo, items in rows.items():
            for name, disposition, detail in items:
                with self.subTest(repo=repo, name=name):
                    self.assertIn(disposition, DISPOSITIONS)
                    self.assertTrue(detail.strip(), f'{repo}/{name} has no anchor or reason')
                    self.assertNotIn('TBD', detail)
                counts = Counter(disposition for _, disposition, _ in items)
                summary = totals[repo]
                self.assertEqual(len(items), summary['total'])
                for disposition in DISPOSITIONS:
                    self.assertEqual(counts[disposition], summary[disposition], f'{repo} {disposition}')
        self.assertEqual(0, sum(totals[name]['missing-fit'] for name in totals))

    def test_implemented_local_anchors_exist(self):
        rows, _ = parse_matrix()
        implemented = [(f'{repo}/{name}', detail) for repo, items in rows.items()
                       for name, disposition, detail in items if disposition == 'implemented']
        implemented.extend((name, detail) for name, disposition, detail in parse_mechanisms()
                           if disposition.strip('*') == 'implemented')
        for name, detail in implemented:
            with self.subTest(name=name):
                anchors = LOCAL_ANCHOR.findall(detail)
                self.assertTrue(anchors, 'implemented disposition needs a checkout anchor')
                for path in anchors:
                    self.assertTrue((ROOT / path).is_file(), f'anchor missing: {path}')


if __name__ == '__main__':
    unittest.main()
