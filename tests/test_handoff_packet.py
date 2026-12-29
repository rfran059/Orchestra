"""Exercise the bounded checkout-only handoff packet renderer."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples' / 'handoff-packet.json'
SCHEMA = 'orchestra.handoff-packet-plan.v1'


def check(name='Unit tests', status='pass', evidence='evidence/unit.log',
          reason='Caller reports the check passed.'):
    return {'name': name, 'status': status, 'evidence': evidence, 'reason': reason}


def decision(question='Install the successor candidate?',
             reason='Installation needs a separate owner decision.',
             evidence='evidence/candidate-receipt.json'):
    return {'question': question, 'reason': reason, 'evidence': evidence}


def plan(**overrides):
    base = {
        'schema': SCHEMA,
        'task': 'Checkout handoff packet',
        'scope': 'Bounded checkout-only handoff for the nominated commit range.',
        'checks': [
            check(),
            check('Native trial', 'unverified', None, 'Not run for this slice; remains open.'),
        ],
        'decisions': [decision()],
        'next_action': 'Review the packet, then run the full check suite on the exact candidate.',
    }
    base.update(overrides)
    return base


class HandoffPacketFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-handoff-')
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.repo = self.dir / 'repo'
        self.repo.mkdir()
        self.plan_path = self.dir / 'plan.json'
        self.env = {key: value for key, value in os.environ.items()
                    if not key.upper().startswith('GIT_')}
        self.env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
        self.git('init', '--quiet', '--object-format=sha1')
        self.git('config', 'user.name', 'Handoff Packet Test')
        self.git('config', 'user.email', 'handoff@example.invalid')
        self.git('config', 'core.autocrlf', 'false')
        self.base = self.commit()

    def git(self, *args, data=None):
        result = subprocess.run(
            ['git', *args], cwd=self.repo, env=self.env,
            input=data if data is not None else b'',
            capture_output=True, check=True, timeout=60,
        )
        return result.stdout.decode('utf-8', errors='replace').strip()

    def commit(self, message='Fixture commit', add=True):
        if add:
            self.git('add', '--all')
        self.git('commit', '--quiet', '--allow-empty', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def base_with_files(self):
        repo = self.repo
        (repo / 'edit.txt').write_text('old\n', encoding='utf-8')
        (repo / 'removed.txt').write_text('remove me\n', encoding='utf-8')
        (repo / 'type.txt').write_text('regular file\n', encoding='utf-8')
        base = self.commit()
        (repo / 'edit.txt').write_text('new\n', encoding='utf-8')
        (repo / 'removed.txt').unlink()
        (repo / 'added.txt').write_text('added\n', encoding='utf-8')
        (repo / 'type.txt').unlink()
        self.git('add', '--all')
        blob = self.git('hash-object', '-w', '--stdin', data=b'edit.txt\n')
        self.git('update-index', '--add', '--cacheinfo', f'120000,{blob},type.txt')
        candidate = self.commit(add=False)
        return base, candidate

    def run_cli(self, payload, base=None, candidate=None, *, repo=None, plan_path=None):
        path = plan_path or self.plan_path
        if payload is not None:
            path.write_text(payload if isinstance(payload, str) else json.dumps(payload),
                            encoding='utf-8')
        args = [sys.executable, '-B', '-m', 'scripts.handoff_packet',
                '--repo', str(repo or self.repo), '--plan', str(path)]
        if base is not None:
            args += ['--base', base]
        if candidate is not None:
            args += ['--candidate', candidate]
        return subprocess.run(args, cwd=ROOT, capture_output=True, text=True,
                              encoding='utf-8', timeout=60)

    def snapshot(self):
        return {
            str(path.relative_to(self.repo)): path.read_bytes()
            for path in sorted(self.repo.rglob('*'))
            if path.is_file() and '.git' not in path.parts
        }

    def assert_refused(self, result, reason='not verified'):
        self.assertEqual(2, result.returncode, result.stderr or result.stdout)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified', result.stderr)
        if reason != 'not verified':
            self.assertIn(reason, result.stderr)


class HandoffPacketRenderTests(HandoffPacketFixture):
    def test_renders_deterministic_report_with_scope_checks_and_decisions(self):
        base, candidate = self.base_with_files()
        data = plan(
            task='# [label](url) `code` <br> & text',
            scope='Scope *emphasis* and <b>html</b>',
            checks=[
                check(),
                check('Native trial', 'unverified', None,
                      'Not run for this slice; remains open.'),
                check('Build', 'fail', 'evidence/build.log', 'Exited nonzero.'),
                check('Router', 'blocked', 'evidence/router.log', 'Host unavailable.'),
            ],
            decisions=[
                decision(),
                decision(
                    'Approve <ul> [release](https://example.invalid)?',
                    'Requires *owner* approval.',
                    'evidence/release plan.md',
                ),
            ],
            next_action='Run [suite](https://example.invalid) next.',
        )
        before = self.snapshot()
        before_status = self.git('status', '--porcelain')

        first = self.run_cli(data, base, candidate)
        self.assertEqual(0, first.returncode, first.stderr)
        self.assertEqual('', first.stderr)
        second = self.run_cli(data, base, candidate)
        self.assertEqual(0, second.returncode, second.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertTrue(first.stdout.endswith('\n'))
        out = first.stdout

        self.assertTrue(out.startswith('# Handoff packet\n'))
        self.assertIn('**Caller-reported handoff.**', out)
        self.assertIn('not an independent verifier', out)
        self.assertIn('were not verified here', out)
        self.assertIn('evidence pointers were not opened', out)
        self.assertIn('never authorizes a commit, install, push, or\n> release.', out)
        self.assertIn(r'- **Task:** \# \[label\](url) \`code\` &lt;br&gt; &amp; text', out)
        self.assertIn(r'- **Scope:** Scope \*emphasis\* and &lt;b&gt;html&lt;/b&gt;', out)
        self.assertIn(f'- **Base:** `{base}`', out)
        self.assertIn(f'- **Candidate:** `{candidate}`', out)
        self.assertIn('## Commit scope (base..candidate)', out)
        self.assertIn('4 path(s): 1 added, 1 deleted, 1 modified, 1 type change(s).', out)
        for row in (
            '- A  "added.txt"',
            '- M  "edit.txt"',
            '- D  "removed.txt"',
            '- T  "type.txt"',
        ):
            self.assertIn(row, out)
        self.assertIn('## Checks (caller-reported; not verified here)', out)
        self.assertIn('4 caller-supplied check(s): 1 pass, 1 fail, 1 blocked, 1 unverified.', out)
        self.assertIn('Failed, blocked, and unverified checks remain unresolved', out)
        self.assertIn(
            '- **pass** - Unit tests - Caller reports the check passed. - '
            'Evidence pointer (caller-supplied, not opened): evidence/unit.log',
            out,
        )
        self.assertIn(
            '- **unverified** - Native trial - Not run for this slice; remains open. - '
            'Evidence pointer (caller-supplied, not opened): (none supplied)',
            out,
        )
        self.assertIn(
            '- **fail** - Build - Exited nonzero. - '
            'Evidence pointer (caller-supplied, not opened): evidence/build.log',
            out,
        )
        self.assertIn(
            '- **blocked** - Router - Host unavailable. - '
            'Evidence pointer (caller-supplied, not opened): evidence/router.log',
            out,
        )
        self.assertIn('## Unresolved owner decisions (not approvals)', out)
        self.assertIn(
            '2 unresolved owner decision(s); listing a decision records no answer '
            'and grants no permission.',
            out,
        )
        self.assertIn(
            '- Install the successor candidate? - Installation needs a separate owner decision. - '
            'Evidence needed to decide (caller-supplied, not opened): evidence/candidate-receipt.json',
            out,
        )
        self.assertIn(
            r'- Approve &lt;ul&gt; \[release\](https://example.invalid)? - Requires \*owner\* approval. - '
            'Evidence needed to decide (caller-supplied, not opened): evidence/release plan.md',
            out,
        )
        self.assertIn('## Next action (caller-supplied; not executed)', out)
        self.assertIn(r'Run \[suite\](https://example.invalid) next.', out)
        self.assertIn('## Limits', out)
        self.assertIn('does not run checks, open evidence pointers, read transcripts,', out)
        self.assertIn('does not establish that any check passed', out)

        for unsafe in (
            '[label](url)', '<br>', '<b>html</b>', '*emphasis*',
            '[release](https://example.invalid)', '[suite](https://example.invalid)',
        ):
            self.assertNotIn(unsafe, out)

        self.assertEqual(before, self.snapshot())
        self.assertEqual(before_status, self.git('status', '--porcelain'))

    def test_changed_paths_are_bounded_escaped_and_counted(self):
        special = 'a-odd [link](url) `code`.md'
        (self.repo / special).write_text('special\n', encoding='utf-8')
        for index in range(104):
            (self.repo / f'f{index:03d}.txt').write_text(f'{index}\n', encoding='utf-8')
        candidate = self.commit()
        result = self.run_cli(plan(checks=[], decisions=[]), self.base, candidate)
        self.assertEqual(0, result.returncode, result.stderr)
        out = result.stdout
        self.assertIn('105 path(s): 105 added, 0 deleted, 0 modified, 0 type change(s).', out)
        self.assertIn('5 additional path(s) omitted from this report; counts above include them.', out)
        self.assertIn(r'- A  "a-odd \[link\](url) \`code\`.md"', out)
        self.assertNotIn('[link](url)', out)
        path_lines = [line for line in out.splitlines() if line.startswith('- A  ')]
        self.assertEqual(100, len(path_lines))

    def test_same_commit_empty_scope_and_lists_are_explicit(self):
        result = self.run_cli(plan(checks=[], decisions=[]), self.base, self.base)
        self.assertEqual(0, result.returncode, result.stderr)
        out = result.stdout
        self.assertIn('0 path(s): 0 added, 0 deleted, 0 modified, 0 type change(s).', out)
        self.assertIn('No changed paths in the nominated commit scope.', out)
        self.assertIn('No checks were supplied; no check is verified by this report.', out)
        self.assertIn('0 caller-supplied check(s): 0 pass, 0 fail, 0 blocked, 0 unverified.', out)
        self.assertIn('0 unresolved owner decision(s);', out)
        self.assertIn('No unresolved owner decisions were supplied.', out)

    def test_does_not_modify_checkout_or_read_evidence_files(self):
        base, candidate = self.base_with_files()
        secret_file = self.dir / 'caller-secret.txt'
        secret_file.write_text('PRIVATE-CALLER-CONTENT-9f3a\n', encoding='utf-8')
        (self.repo / 'edit.txt').write_text('dirty working change\n', encoding='utf-8')
        (self.repo / 'untracked.txt').write_text('untracked working file\n', encoding='utf-8')
        before = self.snapshot()
        before_status = self.git('status', '--porcelain')
        data = plan(
            checks=[check(evidence='../caller-secret.txt')],
            next_action='Read ../caller-secret.txt?',
        )
        result = self.run_cli(data, base, candidate)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('../caller-secret.txt', result.stdout)
        self.assertNotIn('PRIVATE-CALLER-CONTENT-9f3a', result.stdout)
        self.assertNotIn('untracked.txt', result.stdout)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(before_status, self.git('status', '--porcelain'))

    def test_example_plan_renders_through_cli(self):
        base, candidate = self.base_with_files()
        result = self.run_cli(None, base, candidate, plan_path=EXAMPLE)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('', result.stderr)
        out = result.stdout
        self.assertIn('# Handoff packet', out)
        self.assertIn('Checkout handoff packet', out)
        self.assertIn('unverified', out)
        self.assertIn('Unresolved owner decisions (not approvals)', out)
        self.assertIn(f'- **Base:** `{base}`', out)


class HandoffPacketRefusalTests(HandoffPacketFixture):
    def test_refuses_malformed_and_unsafe_plan_fields(self):
        base, candidate = self.base_with_files()
        good = plan()
        one_check = good['checks'][0]
        one_decision = good['decisions'][0]
        bad = [
            'not json',
            '{bad',
            '{"schema": "orchestra.handoff-packet-plan.v1", "schema": "orchestra.handoff-packet-plan.v1"}',
            '{"schema": "orchestra.handoff-packet-plan.v1", "task": NaN}',
            {**good, 'schema': 'orchestra.handoff-packet-plan.v2'},
            {**good, 'extra': 'x'},
            {key: value for key, value in good.items() if key != 'next_action'},
            {**good, 'task': ''},
            {**good, 'task': ' leading'},
            {**good, 'task': 'trailing '},
            {**good, 'task': 'line\nbreak'},
            {**good, 'task': 'tab\there'},
            {**good, 'task': 'control\x1b[31m'},
            {**good, 'task': 'x' * 121},
            {**good, 'task': ['list']},
            {**good, 'scope': 'x' * 401},
            {**good, 'scope': 'line\u2028break'},
            {**good, 'next_action': 'x' * 401},
            {**good, 'checks': 'not a list'},
            {**good, 'checks': [one_check] * 33},
            {**good, 'checks': [{'name': 'x'}]},
            {**good, 'checks': [{**one_check, 'extra': 1}]},
            {**good, 'checks': [check(name='')]},
            {**good, 'checks': [check(name='x' * 121)]},
            {**good, 'checks': [check(name='bad\nname')]},
            {**good, 'checks': [check(status='verified')]},
            {**good, 'checks': [check(status='PASS')]},
            {**good, 'checks': [check(status=None)]},
            {**good, 'checks': [check(status='pass', evidence=None)]},
            {**good, 'checks': [check(status='fail', evidence=None)]},
            {**good, 'checks': [check(status='pass', evidence='')]},
            {**good, 'checks': [check(status='unverified', evidence='')]},
            {**good, 'checks': [check(status='unverified', evidence=' pointer')]},
            {**good, 'checks': [check(reason='')]},
            {**good, 'checks': [check(reason='x' * 301)]},
            {**good, 'checks': [check(reason='bad\nreason')]},
            {**good, 'checks': [check(), check()]},
            {**good, 'decisions': 'not a list'},
            {**good, 'decisions': [one_decision] * 17},
            {**good, 'decisions': [{'question': 'x'}]},
            {**good, 'decisions': [{**one_decision, 'extra': 'x'}]},
            {**good, 'decisions': [decision(question='')]},
            {**good, 'decisions': [decision(question='x' * 241)]},
            {**good, 'decisions': [decision(question='bad\nquestion')]},
            {**good, 'decisions': [decision(reason='')]},
            {**good, 'decisions': [decision(reason='x' * 301)]},
            {**good, 'decisions': [decision(reason='bad\nreason')]},
            {**good, 'decisions': [decision(evidence=None)]},
            {**good, 'decisions': [decision(evidence='')]},
            {**good, 'decisions': [decision(evidence='bad\nevidence')]},
            {**good, 'decisions': [decision(), decision()]},
        ]
        for payload in bad:
            with self.subTest(payload=payload):
                self.assert_refused(self.run_cli(payload, base, candidate))

    def test_refuses_incomplete_or_malformed_scope_arguments(self):
        base, candidate = self.base_with_files()
        blob = self.git('hash-object', '-w', '--stdin', data=b'blob\n')
        cases = (
            (None, candidate, 'required'),
            (base, None, 'required'),
            (base[:12], candidate, 'full 40-digit'),
            ('HEAD', candidate, 'full 40-digit'),
            ('A' * 40, candidate, 'full 40-digit'),
            ('f' * 40, candidate, 'not a locally available commit'),
            (base, blob, 'not a locally available commit'),
            (base, '0' * 40, 'not a locally available commit'),
        )
        for scope_base, candidate_id, reason in cases:
            with self.subTest(base=scope_base, candidate=candidate_id):
                self.assert_refused(
                    self.run_cli(plan(), scope_base, candidate_id), reason
                )

    def test_refuses_non_ancestor_base_even_with_replace_ref(self):
        base, candidate = self.base_with_files()
        empty_tree = self.git('mktree', data=b'')
        other_base = self.git('commit-tree', empty_tree, '-p', self.base, '-m', 'Diverged commit')
        self.git('replace', '--graft', candidate, other_base)
        self.assertEqual(other_base, self.git('merge-base', other_base, candidate))
        result = self.run_cli(plan(), other_base, candidate)
        self.assert_refused(result, 'ancestor of candidate')

    def test_refuses_shallow_history(self):
        base, candidate = self.base_with_files()
        (self.repo / '.git' / 'shallow').write_text(f'{base}\n', encoding='ascii')
        self.assertEqual('true', self.git('rev-parse', '--is-shallow-repository'))
        result = self.run_cli(plan(), base, candidate)
        self.assert_refused(result, 'shallow repositories')

    def test_refuses_non_git_directory(self):
        base, candidate = self.base_with_files()
        other = self.dir / 'not-a-repo'
        other.mkdir()
        result = self.run_cli(plan(), base, candidate, repo=other)
        self.assert_refused(result)

    def test_refuses_missing_oversized_and_non_utf8_plan_files(self):
        base, candidate = self.base_with_files()
        missing = self.dir / 'missing.json'
        self.assert_refused(self.run_cli(None, base, candidate, plan_path=missing), 'input')

        oversized = self.dir / 'oversized.json'
        oversized.write_text(' ' * (64 * 1024 + 1), encoding='utf-8')
        self.assert_refused(self.run_cli(None, base, candidate, plan_path=oversized), 'input')

        invalid = self.dir / 'invalid.json'
        invalid.write_bytes(b'\xff')
        self.assert_refused(self.run_cli(None, base, candidate, plan_path=invalid), 'input')


if __name__ == '__main__':
    unittest.main()
