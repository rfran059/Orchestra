"""Change-directed verification is advice from observed Git scope, not proof."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import verification_plan


class VerificationPlanTests(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.file('docs/usage.md')
        self.file('engine/policy.py')
        self.git('add', '--', 'docs/usage.md', 'engine/policy.py')
        self.git('commit', '-qm', 'Fixture base')
        self.base = self.git('rev-parse', 'HEAD')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True, capture_output=True,
                              text=True, encoding='utf-8').stdout.strip()

    def file(self, relative, content='fixture\n'):
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    def test_documentation_keeps_required_portable_lanes_but_not_host(self):
        self.file('docs/usage.md', 'Change the fixture docs.\n')
        plan = verification_plan.plan(self.repo)
        self.assertEqual('planned', plan['status'])
        self.assertIsNone(plan['base'])
        self.assertEqual(['--require-react', '--require-api'], plan['portable'])
        self.assertEqual([], plan['host'])
        self.assertEqual(['docs/usage.md'], plan['working_paths'])
        self.assertIs(plan['checks_run'], False)

    def test_uses_committed_range_and_working_scope_without_conflating_them(self):
        self.file('engine/policy.py', '# changed policy\n')
        self.git('add', '--', 'engine/policy.py')
        self.git('commit', '-qm', 'Change routing rules')
        self.file('desktop/plugin.js', '// untracked operator view\n')
        plan = verification_plan.plan(self.repo, base=self.base)
        self.assertEqual('planned', plan['status'])
        self.assertEqual(self.base, plan['base'])
        self.assertEqual(['engine/policy.py'], plan['committed_paths'])
        self.assertEqual(['desktop/plugin.js'], plan['working_paths'])
        self.assertIn('--classified-admission', plan['host'])
        self.assertIn('--timeline-render', plan['host'])
        self.assertIn('--workflow-lifecycle', plan['host'])
        self.assertIs(plan['checks_run'], False)

    def test_rename_checks_source_even_if_target_looks_documentary(self):
        self.git('mv', 'engine/policy.py', 'docs/removed-policy.md')
        plan = verification_plan.plan(self.repo)
        self.assertEqual(['docs/removed-policy.md', 'engine/policy.py'], plan['working_paths'])
        self.assertIn('--bound-start-gate', plan['host'])

    def test_committed_rename_checks_source_even_if_target_looks_documentary(self):
        self.git('mv', 'engine/policy.py', 'docs/removed-policy.md')
        self.git('commit', '-qm', 'Move the policy file')
        plan = verification_plan.plan(self.repo, base=self.base)
        self.assertEqual([], plan['working_paths'])
        self.assertEqual(['docs/removed-policy.md', 'engine/policy.py'], plan['committed_paths'])
        self.assertIn('--bound-start-gate', plan['host'])

    def test_hidden_index_path_prevents_reduced_advice(self):
        self.git('update-index', '--assume-unchanged', 'engine/policy.py')
        self.file('engine/policy.py', '# hidden policy change\n')
        result = verification_plan.plan(self.repo)
        self.assertEqual('not_verified', result['status'])
        self.assertEqual(['hidden_index_entries'], result['reasons'])
        self.assertEqual([], result['portable'])
        self.assertEqual([], result['host'])

    def test_host_advice_includes_cross_group_consumers(self):
        cases = (
            ('engine/workflow.py', ('--context-budget', '--workflow-lifecycle')),
            ('engine/workflow_store.py', ('--context-budget', '--workflow-lifecycle')),
            ('dashboard/plugin_api.py', ('--classified-admission', '--bound-outcomes', '--timeline-render')),
            ('desktop/plugin.js', ('--bound-start-loopback', '--bound-outcomes', '--timeline-render')),
        )
        for path, flags in cases:
            with self.subTest(path=path):
                self.file(path)
                try:
                    plan = verification_plan.plan(self.repo)
                    self.assertEqual([path], plan['working_paths'])
                    for flag in flags:
                        self.assertIn(flag, plan['host'])
                finally:
                    (self.repo / path).unlink()

    def test_unknown_paths_cannot_reduce_verification(self):
        for path in ('.github/workflows/local.yml', 'dashboard/new_runtime.py'):
            with self.subTest(path=path):
                self.file(path)
                try:
                    plan = verification_plan.plan(self.repo)
                    self.assertEqual('planned', plan['status'])
                    self.assertEqual([path], plan['working_paths'])
                    self.assertIn('--context-budget', plan['host'])
                    self.assertIn('--ordered-steps', plan['host'])
                    self.assertIn('--workflow-lifecycle', plan['host'])
                    self.assertIs(plan['checks_run'], False)
                finally:
                    (self.repo / path).unlink()

    def test_invalid_base_has_no_actionable_plan(self):
        result = verification_plan.plan(self.repo, base='HEAD')
        self.assertEqual('not_verified', result['status'])
        self.assertIn('invalid_base', result['reasons'])
        self.assertEqual([], result['portable'])
        self.assertEqual([], result['host'])

    def test_omitted_inventory_cannot_recommend_incomplete_plan(self):
        for index in range(101):
            self.file(f'docs/note-{index}.md')
        result = verification_plan.plan(self.repo)
        self.assertEqual('not_verified', result['status'])
        self.assertIn('working_scope_truncated', result['reasons'])
        self.assertEqual([], result['portable'])
        self.assertEqual([], result['host'])

    def commit_floor(self, content):
        self.file('.orchestra/proof-floor.json', content)
        self.git('add', '--', '.orchestra/proof-floor.json')
        self.git('commit', '-qm', 'Set proof floor')
        return self.git('rev-parse', 'HEAD')

    def test_docs_only_candidate_keeps_trusted_host_lane(self):
        trusted = self.commit_floor(
            '{"schema":"orchestra.proof-floor.v1","required_lanes":["host.context-budget"]}')
        self.file('docs/usage.md', 'Candidate docs\n')
        self.git('commit', '-qam', 'Docs only')
        legacy = verification_plan.plan(self.repo, base=trusted)
        self.assertEqual([], legacy['host'])
        self.assertNotIn('lanes', legacy)

        checkout = Path(verification_plan.__file__).resolve().parents[1]
        cli = subprocess.run([sys.executable, '-B', '-m', 'scripts.verification_plan', '--repo', str(self.repo),
                              '--trusted-base', trusted, '--json'], cwd=checkout, check=False,
                             capture_output=True, text=True)
        self.assertEqual(0, cli.returncode, cli.stderr)
        result = json.loads(cli.stdout)
        self.assertEqual('orchestra.verification-plan.v2', result['schema'])
        self.assertEqual('planned', result['status'])
        self.assertEqual(trusted, result['base'])
        self.assertEqual(trusted, result['trusted_base'])
        self.assertEqual(['docs/usage.md'], result['committed_paths'])
        self.assertEqual(['--context-budget'], result['host'])
        self.assertEqual([], result['working_paths'])
        self.assertEqual({'portable.require-react': ['candidate_scope'],
                          'portable.require-api': ['candidate_scope'],
                          'host.context-budget': ['trusted_floor']}, result['lanes'])
        self.assertIs(result['checks_run'], False)

    def test_trusted_floor_unions_candidate_lanes_with_explicit_reasons(self):
        trusted = self.commit_floor(
            '{"schema":"orchestra.proof-floor.v1","required_lanes":'
            '["host.context-budget","host.classified-admission"]}')
        self.file('engine/policy.py', '# changed policy\n')
        result = verification_plan.plan(self.repo, trusted_base=trusted)
        self.assertEqual('planned', result['status'])
        self.assertEqual(['candidate_scope', 'trusted_floor'], result['lanes']['host.classified-admission'])
        self.assertEqual(['candidate_scope'], result['lanes']['host.timeline-render'])
        self.assertEqual(['trusted_floor'], result['lanes']['host.context-budget'])
        self.assertEqual(1, result['host'].count('--classified-admission'))
        self.assertIn('--context-budget', result['host'])

    def test_neither_candidate_commit_nor_working_tree_supplies_floor(self):
        trusted = self.commit_floor(
            '{"schema":"orchestra.proof-floor.v1","required_lanes":["host.context-budget"]}')
        candidate = self.commit_floor(
            '{"schema":"orchestra.proof-floor.v1","required_lanes":["host.ordered-steps"]}')
        self.file('.orchestra/proof-floor.json', '{"schema":"orchestra.proof-floor.v1",'
                                                '"required_lanes":["host.timeline-render"]}')
        result = verification_plan.plan(self.repo, base=candidate, trusted_base=trusted)
        self.assertEqual('planned', result['status'])
        self.assertEqual(candidate, result['base'])
        self.assertEqual(['trusted_floor'], [reason for reason in result['lanes']['host.context-budget']
                                             if reason != 'candidate_scope'])
        self.assertEqual(['candidate_scope'], result['lanes']['host.ordered-steps'])
        self.assertEqual(['candidate_scope'], result['lanes']['host.timeline-render'])

    def assert_refuses_trusted_floor(self, trusted, reason):
        result = verification_plan.plan(self.repo, trusted_base=trusted)
        self.assertEqual('not_verified', result['status'])
        self.assertIn(reason, result['reasons'])
        self.assertEqual([], result['portable'])
        self.assertEqual([], result['host'])
        self.assertEqual({}, result['lanes'])
        self.assertIs(result['checks_run'], False)

    def test_missing_trusted_floor_is_not_replaced_by_candidate_floor(self):
        self.commit_floor('{"schema":"orchestra.proof-floor.v1","required_lanes":["host.context-budget"]}')
        self.assert_refuses_trusted_floor(self.base, 'trusted_floor_missing')

    def test_trusted_base_must_be_a_full_existing_ancestor(self):
        sibling = self.commit_floor(
            '{"schema":"orchestra.proof-floor.v1","required_lanes":["host.context-budget"]}')
        self.git('checkout', '--detach', self.base)
        self.file('docs/usage.md', 'Different history\n')
        self.git('commit', '-qam', 'Divergent candidate')
        for name, reason in (('HEAD', 'invalid_trusted_base'), (sibling[:12], 'invalid_trusted_base'),
                             ('0' * len(sibling), 'trusted_base_unavailable'),
                             (sibling, 'trusted_base_not_ancestor')):
            with self.subTest(name=name):
                self.assert_refuses_trusted_floor(name, reason)

    def test_malformed_or_oversized_trusted_floor_never_recommends_checks(self):
        cases = (
            ('not JSON', 'trusted_floor_invalid'),
            ('{"schema":"orchestra.proof-floor.v2","required_lanes":["host.context-budget"]}',
             'trusted_floor_invalid'),
            ('{"schema":"orchestra.proof-floor.v1","required_lanes":["--context-budget"]}',
             'trusted_floor_invalid'),
            ('{"schema":"orchestra.proof-floor.v1","required_lanes":[]}', 'trusted_floor_invalid'),
            ('{"schema":"orchestra.proof-floor.v1","required_lanes":["host.context-budget",'
             '"host.context-budget"]}', 'trusted_floor_invalid'),
            ('{"schema":"orchestra.proof-floor.v1","required_lanes":["host.context-budget"],'
             '"required_lanes":["host.timeline-render"]}', 'trusted_floor_invalid'),
            ('{"schema":"orchestra.proof-floor.v1","required_lanes":["host.context-budget"]}'
             + ' ' * (16 * 1024), 'trusted_floor_too_large'),
        )
        for content, reason in cases:
            with self.subTest(reason=reason, content=content[:120]):
                trusted = self.commit_floor(content)
                self.assert_refuses_trusted_floor(trusted, reason)

    def test_recommended_flags_are_recognized_by_the_local_runner(self):
        checkout = Path(verification_plan.__file__).resolve().parents[1]
        help_result = subprocess.run([sys.executable, '-B', 'scripts/verify.py', '--help'], cwd=checkout,
                                     check=True, capture_output=True, text=True)
        for flag in ('--host-source', *verification_plan.PORTABLE,
                     *(flag for flags in verification_plan.HOST_GROUPS.values() for flag in flags)):
            with self.subTest(flag=flag):
                self.assertIn(flag, help_result.stdout)
