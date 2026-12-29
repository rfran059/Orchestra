"""Exercise the offline verification-runbook and feature-map renderer."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples' / 'verification-runbook.json'
RUNBOOK_PATH = 'verification/README.md'
INDEX_PATH = 'verification/features/README.md'


def recipe(summary='Run the project check', command='python -B scripts/verify.py',
           expected='The project check reports the current state.'):
    return {'summary': summary, 'command': command, 'expected': expected}


def feature(identifier='route-check', **overrides):
    base = {
        'id': identifier,
        'title': 'Route check readback',
        'user_path': ['Open the operator Settings page', 'Select the main model alias'],
        'drive': ['Run the documented check command', 'Read the JSON report from stdout'],
        'subfeatures': ['Alias list readback', 'Refusal on an unknown alias'],
        'gotchas': ['The check never contacts a provider'],
        'locator': 'scripts/verify.py',
        'proof': 'verify.py checks the declared route and exits nonzero on a mismatch',
    }
    base.update(overrides)
    return base


def plan(**overrides):
    base = {
        'schema': 'orchestra.verification-runbook-plan.v1',
        'project': 'Fixture Project',
        'runbook': {
            'launch': recipe('Start the local fixture', 'python -B scripts/launch.py', 'The fixture serves on its loopback port.'),
            'doctor': recipe('Inspect the fixture checkout', 'python -B -m scripts.doctor --repo .', 'Doctor lists the current checkout facts.'),
            'evidence': recipe('Collect a bound local record', 'python -B -m scripts.project_workflow evidence --repo . -- true', 'The record binds the checkout bytes.'),
            'cleanup': recipe('Stop the local fixture', 'python -B scripts/cleanup.py', 'Temporary fixture state is removed.'),
        },
        'features': [
            feature(),
            feature('policy-edit', title='Policy edit readback',
                    user_path=['Open Settings', 'Edit a policy field and blur the input'],
                    drive=['Save the policy change', 'Reload Settings and read the value back'],
                    subfeatures=['Revision conflict refusal'],
                    gotchas=['Readback requires the current revision'],
                    locator='tests/test_policy_readback.py',
                    proof='test_policy_readback asserts the saved value survives reload'),
        ],
    }
    base.update(overrides)
    return base


class VerificationRunbookFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='orchestra-runbook-')
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.plan_path = self.dir / 'plan.json'

    def run_cli(self, payload, *, cwd=None, env=None):
        self.plan_path.write_text(payload if isinstance(payload, str) else json.dumps(payload),
                                  encoding='utf-8')
        return subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.verification_runbook', '--plan', str(self.plan_path)],
            cwd=cwd or ROOT, capture_output=True, text=True, timeout=60, env=env,
        )

    def refused(self, payload):
        result = self.run_cli(payload)
        self.assertEqual(2, result.returncode, result.stderr or result.stdout)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified', result.stderr)
        return result


class VerificationRunbookRenderTests(VerificationRunbookFixture):
    def test_renders_a_deterministic_markdown_map_with_useful_content(self):
        first = self.run_cli(plan())
        self.assertEqual(0, first.returncode, first.stderr)
        second = self.run_cli(plan())
        self.assertEqual(0, second.returncode, second.stderr)
        self.assertEqual(first.stdout, second.stdout)

        pages = json.loads(first.stdout)
        self.assertEqual([
            'verification/README.md',
            'verification/features/README.md',
            'verification/features/policy-edit.md',
            'verification/features/route-check.md',
        ], sorted(pages))
        self.assertTrue(all(isinstance(path, str) and path.endswith('.md') for path in pages))
        self.assertTrue(all(isinstance(content, str) and content.endswith('\n') for content in pages.values()))

        runbook = pages[RUNBOOK_PATH]
        self.assertIn('# Fixture Project verification runbook', runbook)
        self.assertIn('Plan-only and unexercised', runbook)
        self.assertIn('ran no commands', runbook)
        self.assertIn('transfers no proof', runbook)
        for heading in ('## Launch', '## Doctor', '## Evidence', '## Cleanup', '## Feature map'):
            self.assertIn(heading, runbook)
        self.assertIn('python -B scripts/launch.py', runbook)
        self.assertIn('python -B -m scripts.doctor --repo .', runbook)
        self.assertIn('python -B -m scripts.project_workflow evidence --repo . -- true', runbook)
        self.assertIn('python -B scripts/cleanup.py', runbook)
        self.assertIn('Runtime verification remains operator work', runbook)
        self.assertIn('[the feature index](features/README.md)', runbook)

        index = pages[INDEX_PATH]
        self.assertIn('# Fixture Project feature map', index)
        self.assertIn('Plan-only', index)
        self.assertIn('| Feature | ID | User path | Check locator | Recorded state |', index)
        self.assertIn('[Route check readback](route-check.md)', index)
        self.assertIn('[Policy edit readback](policy-edit.md)', index)
        self.assertIn('`scripts/verify.py`', index)
        self.assertIn('unexercised', index)
        self.assertIn('[Verification runbook](../README.md)', index)

        page = pages['verification/features/route-check.md']
        self.assertIn('# Route check readback', page)
        self.assertIn('Plan-only', page)
        self.assertIn('[Runbook](../README.md)', page)
        self.assertIn('[Feature index](README.md)', page)
        for heading in (
            '## Sub-features', '## How to get to it (user POV)', '## Driving it',
            '## Where the check lives', '## Gotchas', '## Maintenance',
        ):
            self.assertIn(heading, page)
        self.assertIn('1. Open the operator Settings page', page)
        self.assertIn('1. Run the documented check command', page)
        self.assertIn('- Alias list readback', page)
        self.assertIn('- The check never contacts a provider', page)
        self.assertIn('`scripts/verify.py`', page)
        self.assertIn('verify.py checks the declared route and exits nonzero on a mismatch', page)
        self.assertIn('**Recorded state:** `unexercised`', page)
        self.assertIn('did not open the locator or run the proof', page)
        self.assertIn('Rerender this page from a revised spec', page)

    def test_marks_recorded_state_as_operator_supplied_and_never_authoritative(self):
        data = plan()
        data['features'][0]['recorded_state'] = {
            'status': 'recorded-pass',
            'evidence': 'evidence/route-check-run.json',
        }
        result = self.run_cli(data)
        self.assertEqual(0, result.returncode, result.stderr)
        pages = json.loads(result.stdout)
        page = pages['verification/features/route-check.md']
        self.assertIn('`recorded-pass`', page)
        self.assertIn('operator-supplied', page)
        self.assertIn('not verified or authenticated by this renderer', page)
        self.assertIn('`evidence/route-check-run.json`', page)
        self.assertIn('does not transfer proof or approval', page)
        index = pages[INDEX_PATH]
        self.assertIn('`recorded-pass`', index)
        self.assertIn('1 recorded', index)

        data['features'][0]['recorded_state'] = {'status': 'unexercised', 'evidence': None}
        result = self.run_cli(data)
        self.assertEqual(0, result.returncode, result.stderr)
        page = json.loads(result.stdout)['verification/features/route-check.md']
        self.assertIn('**Recorded state:** `unexercised`', page)

    def test_example_file_renders_the_expected_map_via_cli(self):
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.verification_runbook', '--plan', str(EXAMPLE)],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        pages = json.loads(result.stdout)
        self.assertIn(RUNBOOK_PATH, pages)
        self.assertIn(INDEX_PATH, pages)
        feature_pages = sorted(path for path in pages
                               if path.startswith('verification/features/') and path != INDEX_PATH)
        self.assertGreaterEqual(len(feature_pages), 2)
        self.assertTrue(all(path.endswith('.md') for path in feature_pages))
        self.assertIn('Orchestra', pages[RUNBOOK_PATH])

    def test_example_commands_and_locators_are_concrete_and_available(self):
        data = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        identifiers = [item['id'] for item in data['features']]
        self.assertEqual(sorted(identifiers), identifiers)
        for item in data['features']:
            self.assertTrue((ROOT / item['locator']).is_file(), item['locator'])
        texts = [recipe['command'] for recipe in data['runbook'].values()]
        for item in data['features']:
            texts.extend(item['drive'])
        for text in texts:
            self.assertFalse(text.lstrip().startswith('#'), text)
            for relative in re.findall(r'(?:scripts|examples|tests)/[A-Za-z0-9_./-]+\.py', text):
                self.assertTrue((ROOT / relative).is_file(), relative)
            for module in re.findall(r'-m scripts\.([A-Za-z0-9_]+)', text):
                self.assertTrue((ROOT / 'scripts' / f'{module}.py').is_file(), module)

    def test_feature_input_order_does_not_change_rendered_output(self):
        data = plan()
        reordered = {**data, 'features': list(reversed(data['features']))}
        first = self.run_cli(data)
        second = self.run_cli(reordered)
        self.assertEqual(0, first.returncode, first.stderr)
        self.assertEqual(0, second.returncode, second.stderr)
        self.assertEqual(first.stdout, second.stdout)
        index = json.loads(first.stdout)[INDEX_PATH]
        self.assertLess(index.index('[Policy edit readback](policy-edit.md)'),
                        index.index('[Route check readback](route-check.md)'))

    def test_escapes_markdown_html_and_autolinks_in_user_text(self):
        bad_project = '# [x](https://e.invalid) <b> & *y*'
        bad_title = '# [label](https://example.invalid) <b> & *x*'
        escaped_project = (r'\# \[x\](https\://e.invalid) &lt;b&gt; &amp; \*y\*')
        escaped_title = (r'\# \[label\](https\://example.invalid) &lt;b&gt; &amp; \*x\*')
        command = "python -B scripts/verify.py --label '<b>*x*</b>'"
        base_plan = plan()
        data = plan(
            project=bad_project,
            runbook={
                **base_plan['runbook'],
                'launch': recipe(
                    summary='Run [launch](https://example.invalid) <b>*now*</b>',
                    command=command,
                    expected='Expect <https://example.invalid> & www.example.invalid',
                ),
            },
            features=[feature(
                title=bad_title,
                user_path=['- [click](https://example.invalid) <i>|</i>', '#2 item', '> quote'],
                drive=['| pipe | <script>x</script>'],
                subfeatures=['*item* www.example.invalid'],
                gotchas=['mail user@example.invalid'],
                proof='proof [link](https://example.invalid) <b>&</b>',
            )],
        )
        result = self.run_cli(data)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(result.stdout.isascii())
        self.assertEqual('', result.stderr)
        pages = json.loads(result.stdout)
        runbook = pages[RUNBOOK_PATH]
        index = pages[INDEX_PATH]
        page = pages['verification/features/route-check.md']

        self.assertIn(f'# {escaped_project} verification runbook', runbook)
        self.assertIn(f'# {escaped_project} feature map', index)
        self.assertIn(f'# {escaped_title}', page)
        self.assertIn(f'[{escaped_title}](route-check.md)', index)
        self.assertIn(f'    {command}\n', runbook)
        self.assertIn(r'1. \- \[click\](https\://example.invalid) &lt;i&gt;\|&lt;/i&gt;', page)
        self.assertIn(r'2. \#2 item', page)
        self.assertIn(r'3. &gt; quote', page)
        self.assertIn(r'1. \| pipe \| &lt;script&gt;x&lt;/script&gt;', page)
        self.assertIn(r'- \*item\* www\.example.invalid', page)
        self.assertIn(r'- mail user\@example.invalid', page)
        self.assertIn(r'proof \[link\](https\://example.invalid) &lt;b&gt;&amp;&lt;/b&gt;', page)
        self.assertIn(r'&lt;https\://example.invalid&gt; &amp; www\.example.invalid', runbook)
        self.assertIn(r'\[click\](https\://example.invalid) &lt;i&gt;\|&lt;/i&gt;', index)

        combined = (runbook + index + page).replace(f'    {command}\n', '')
        for unsafe in (
            '<b>', '</b>', '<i>', '<script>', '[label](https://', '[click](https://',
            '[link](https://', 'https://', 'http://', 'www.', 'user@example.invalid',
        ):
            self.assertNotIn(unsafe, combined)

    def test_permits_empty_gotchas_and_subfeatures_with_explicit_note(self):
        result = self.run_cli(plan(features=[feature(gotchas=[], subfeatures=[])]))
        self.assertEqual(0, result.returncode, result.stderr)
        page = json.loads(result.stdout)['verification/features/route-check.md']
        self.assertIn('## Sub-features\n\nNo sub-features were supplied in the plan.\n', page)
        self.assertIn('## Gotchas\n\nNo gotchas were supplied in the plan.\n', page)

    def test_non_ascii_printable_text_stays_portable_json_on_legacy_stdout(self):
        data = plan(
            project='Café 日本語',
            features=[feature(
                title='Route — café',
                user_path=['Ouvrir Réglages — 日本語', 'Lire l’état'],
                proof='Vérifie l’état ✓',
            )],
        )
        env = {**os.environ, 'PYTHONIOENCODING': 'ascii'}
        result = self.run_cli(data, env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(result.stdout.isascii())
        self.assertIn('\\u2192', result.stdout)
        pages = json.loads(result.stdout)
        self.assertIn('# Café 日本語 verification runbook', pages[RUNBOOK_PATH])
        page = pages['verification/features/route-check.md']
        self.assertIn('# Route — café', page)
        self.assertIn('1. Ouvrir Réglages — 日本語', page)
        self.assertIn('Vérifie l’état ✓', page)

    def test_generated_runbook_exercises_tiny_project_end_to_end(self):
        project = self.dir / 'tiny-project'
        scripts = project / 'scripts'
        scripts.mkdir(parents=True)
        fixtures = {
            'fixture_launch.py': (
                "import json\n"
                "from pathlib import Path\n"
                "state = Path('fixture-state')\n"
                "state.mkdir(exist_ok=True)\n"
                "(state / 'launched.json').write_text(json.dumps({'launched': True}) + '\\n', encoding='utf-8')\n"
                "print('fixture launched')\n"
            ),
            'fixture_doctor.py': (
                "import json\n"
                "from pathlib import Path\n"
                "report = {'schema': 'fixture.doctor.v1', "
                "'launched': (Path('fixture-state') / 'launched.json').is_file()}\n"
                "print(json.dumps(report, sort_keys=True))\n"
                "raise SystemExit(0 if report['launched'] else 2)\n"
            ),
            'fixture_evidence.py': (
                "import json\n"
                "from pathlib import Path\n"
                "out = Path('evidence')\n"
                "out.mkdir(exist_ok=True)\n"
                "record = {'schema': 'fixture.evidence.v1', 'exit_code': 0, "
                "'launched': (Path('fixture-state') / 'launched.json').is_file()}\n"
                "(out / 'tiny-project.json').write_text(json.dumps(record, sort_keys=True) + '\\n', encoding='utf-8')\n"
                "print(json.dumps(record, sort_keys=True))\n"
            ),
            'fixture_cleanup.py': (
                "import shutil\n"
                "from pathlib import Path\n"
                "target = Path('fixture-state')\n"
                "if target.exists():\n"
                "    shutil.rmtree(target)\n"
                "print('fixture cleaned')\n"
            ),
        }
        for name, source in fixtures.items():
            (scripts / name).write_text(source, encoding='utf-8')

        def command(name):
            return f'"{sys.executable}" -B scripts/{name}'

        base = plan(
            project='Tiny Fixture Project',
            runbook={
                'launch': recipe('Start the tiny fixture', command('fixture_launch.py'),
                                 'The fixture creates its local state marker.'),
                'doctor': recipe('Inspect the tiny fixture', command('fixture_doctor.py'),
                                 'The doctor reports the launched marker.'),
                'evidence': recipe('Record the tiny fixture check', command('fixture_evidence.py'),
                                   'A JSON record is printed and saved under evidence/.'),
                'cleanup': recipe('Remove the tiny fixture state', command('fixture_cleanup.py'),
                                  'The state marker is removed and saved evidence remains.'),
            },
            features=[
                feature('tiny-launch', title='Tiny launch', locator='scripts/fixture_launch.py',
                        user_path=['Open the tiny project'], drive=['Run the generated launch command'],
                        subfeatures=[], gotchas=[], proof='The fixture reports its launch state.'),
                feature('tiny-doctor', title='Tiny doctor', locator='scripts/fixture_doctor.py',
                        user_path=['Open the tiny project'], drive=['Run the generated doctor command'],
                        subfeatures=[], gotchas=[], proof='The fixture reports whether launch ran.'),
                feature('tiny-evidence', title='Tiny evidence', locator='scripts/fixture_evidence.py',
                        user_path=['Open the tiny project'], drive=['Run the generated evidence command'],
                        subfeatures=[], gotchas=[], proof='The fixture prints and saves a JSON record.'),
                feature('tiny-cleanup', title='Tiny cleanup', locator='scripts/fixture_cleanup.py',
                        user_path=['Open the tiny project'], drive=['Run the generated cleanup command'],
                        subfeatures=[], gotchas=[], proof='The fixture removes only its state marker.'),
            ],
        )
        first = self.run_cli(base)
        self.assertEqual(0, first.returncode, first.stderr)
        pages = json.loads(first.stdout)
        self.assertFalse((project / 'fixture-state').exists())
        self.assertFalse((project / 'evidence').exists())
        for relative, content in pages.items():
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')

        runbook = (project / RUNBOOK_PATH).read_text(encoding='utf-8')
        commands = {}
        for part in re.split(r'^## ', runbook, flags=re.M)[1:]:
            heading, _, body = part.partition('\n')
            match = re.search(
                r'^\*\*Command \(operator-run; not executed by this renderer\):\*\*\n\n    ([^\n]+)\n',
                body, flags=re.M,
            )
            if match:
                commands[heading] = match.group(1)
        expected_commands = {
            'Launch': base['runbook']['launch']['command'],
            'Doctor': base['runbook']['doctor']['command'],
            'Evidence': base['runbook']['evidence']['command'],
            'Cleanup': base['runbook']['cleanup']['command'],
        }
        self.assertEqual(expected_commands, commands)

        def run_generated(label):
            # The command line comes only from this test's trusted fixture plan;
            # running it proves the generated runbook command is exact and usable.
            result = subprocess.run(commands[label], cwd=project, shell=True,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(0, result.returncode, result.stderr or result.stdout)
            return result.stdout

        self.assertIn('fixture launched', run_generated('Launch'))
        self.assertTrue((project / 'fixture-state' / 'launched.json').is_file())
        self.assertTrue(json.loads(run_generated('Doctor'))['launched'])
        evidence_output = json.loads(run_generated('Evidence'))
        self.assertEqual({'schema': 'fixture.evidence.v1', 'exit_code': 0, 'launched': True},
                         evidence_output)
        evidence_path = project / 'evidence' / 'tiny-project.json'
        evidence_bytes = evidence_path.read_bytes()
        self.assertEqual(evidence_output, json.loads(evidence_bytes.decode('utf-8')))

        recorded = plan(
            project='Tiny Fixture Project',
            runbook=base['runbook'],
            features=[
                {**base['features'][0],
                 'recorded_state': {'status': 'unexercised', 'evidence': None}},
                {**base['features'][1],
                 'recorded_state': {'status': 'recorded-pass',
                                    'evidence': 'evidence/tiny-project.json'}},
                {**base['features'][2],
                 'recorded_state': {'status': 'recorded-fail',
                                    'evidence': 'evidence/tiny-project.json'}},
                {**base['features'][3],
                 'recorded_state': {'status': 'recorded-blocked',
                                    'evidence': 'evidence/tiny-project.json'}},
            ],
        )
        second = self.run_cli(recorded)
        self.assertEqual(0, second.returncode, second.stderr)
        readback = json.loads(second.stdout)
        self.assertIn('1 unexercised, 3 operator-recorded', readback[RUNBOOK_PATH])
        self.assertIn('1 unexercised, 3 recorded (operator-supplied; not verified or authenticated by this renderer)',
                      readback[INDEX_PATH])
        self.assertIn('**Recorded state:** `unexercised`',
                      readback['verification/features/tiny-launch.md'])
        for feature_id, status in (
            ('tiny-doctor', 'recorded-pass'),
            ('tiny-evidence', 'recorded-fail'),
            ('tiny-cleanup', 'recorded-blocked'),
        ):
            page = readback[f'verification/features/{feature_id}.md']
            self.assertIn(f'**Recorded state:** `{status}`', page)
            self.assertIn('operator-supplied; not verified or authenticated by this renderer', page)
            self.assertIn('Evidence pointer: `evidence/tiny-project.json`', page)
            self.assertIn('This recorded state does not transfer proof or approval.', page)
            self.assertNotIn('skipped checks', page)
            self.assertNotIn('approval granted', page)
        for relative, content in readback.items():
            target = project / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')
            self.assertEqual(content, target.read_text(encoding='utf-8'))
        self.assertEqual(evidence_bytes, evidence_path.read_bytes())

        self.assertIn('fixture cleaned', run_generated('Cleanup'))
        self.assertFalse((project / 'fixture-state').exists())
        self.assertTrue(evidence_path.is_file())
        self.assertEqual(evidence_bytes, evidence_path.read_bytes())


class VerificationRunbookRefusalTests(VerificationRunbookFixture):
    def test_rejects_malformed_envelopes_and_fields(self):
        base = plan()
        bad = [
            'not json',
            {**base, 'schema': 'wrong'},
            {k: v for k, v in base.items() if k != 'project'},
            {**base, 'extra': 'x'},
            {**base, 'project': ''},
            {**base, 'project': ' leading'},
            {**base, 'project': 'line\nbreak'},
            {**base, 'project': 'x' * 81},
            {**base, 'runbook': {'launch': base['runbook']['launch']}},
            {**base, 'runbook': {**base['runbook'], 'launch': {'summary': 'x'}}},
            {**base, 'runbook': {**base['runbook'], 'launch': recipe(command='')}},
            {**base, 'runbook': {**base['runbook'], 'launch': recipe(command='x\ny')}},
            {**base, 'features': []},
            {**base, 'features': [feature(), feature()]},
            {**base, 'features': [feature('Route Check')]},
            {**base, 'features': [{k: v for k, v in feature().items() if k != 'proof'}]},
            {**base, 'features': [feature(user_path=[])]},
            {**base, 'features': [feature(drive=[])]},
            {**base, 'features': [feature(title='')]},
            {**base, 'features': [feature(locator='')]},
            {**base, 'features': [feature(proof='')]},
            {**base, 'features': [feature(user_path=['ok', 'bad\nstep'])]},
            {**base, 'features': [feature(gotchas='not a list')]},
        ]
        for payload in bad:
            with self.subTest(payload=payload):
                self.refused(payload)

    def test_refuses_duplicate_json_keys_and_nonfinite_constants(self):
        for raw in (
            '{"schema": "orchestra.verification-runbook-plan.v1", "schema": "orchestra.verification-runbook-plan.v1"}',
            '{"schema": "orchestra.verification-runbook-plan.v1", "project": "x", '
            '"runbook": {"launch": {"summary": "a", "command": "b", "expected": "c"}, '
            '"doctor": {"summary": "a", "command": "b", "expected": "c"}, '
            '"evidence": {"summary": "a", "command": "b", "expected": "c"}, '
            '"cleanup": {"summary": "a", "command": "b", "expected": "c"}}, "features": []}',
            '{"schema": "orchestra.verification-runbook-plan.v1", "project": NaN}',
        ):
            with self.subTest(raw=raw):
                self.refused(raw)

    def test_refuses_malicious_and_unsafe_paths_and_feature_ids(self):
        bad_paths = [
            '/etc/passwd',
            '../escape.py',
            'tests/../escape.py',
            'tests\\escape.py',
            'C:/Windows/system32.py',
            'C:relative.py',
            'tests//test.py',
            'tests/./test.py',
            'tests/test.py/',
            'tests/test.py ',
            'tests/..',
            'tests/.git/HEAD',
            'tests/con.py',
            'tests/' + 'a' * 250,
            'tests/\x00evil.py',
            'tests/evil*.py',
            'tests/test.py|cat',
            'tests/test`x`.py',
            '',
        ]
        for path in bad_paths:
            with self.subTest(path=path):
                self.refused(plan(features=[feature(locator=path)]))
        for bad_id in ('README', 'readme', 'con', 'COM1', 'a/b', 'a\\b', '../x', 'a b',
                       'UPPER', '-start', 'x' * 49, 'a.b', '', 'a\x00b'):
            with self.subTest(identifier=bad_id):
                self.refused(plan(features=[feature(bad_id)]))
        self.refused(plan(features=[feature('route-check'), feature('route-check')]))

    def test_refuses_nonprintable_separators_bidi_and_lone_surrogates(self):
        base = plan()

        def with_recipe(**overrides):
            return plan(runbook={**base['runbook'], 'launch': recipe(**overrides)})

        fields = [
            ('project', lambda value: plan(project='bad' + value + 'value')),
            ('summary', lambda value: with_recipe(summary='bad' + value + 'value')),
            ('command', lambda value: with_recipe(command='bad' + value + 'value')),
            ('expected', lambda value: with_recipe(expected='bad' + value + 'value')),
            ('title', lambda value: plan(features=[feature(
                title='bad' + value + 'value')])),
            ('user_path', lambda value: plan(features=[feature(
                user_path=['bad' + value + 'value'])])),
            ('drive', lambda value: plan(features=[feature(
                drive=['bad' + value + 'value'])])),
            ('subfeatures', lambda value: plan(features=[feature(
                subfeatures=['bad' + value + 'value'])])),
            ('gotchas', lambda value: plan(features=[feature(
                gotchas=['bad' + value + 'value'])])),
            ('proof', lambda value: plan(features=[feature(
                proof='bad' + value + 'value')])),
        ]
        for character in ('\x1b', '\u2028', '\u202e', '\ud800', '\u200b'):
            for name, build in fields:
                with self.subTest(field=name, character=repr(character)):
                    self.refused(build(character))
        for character in ('\x7f', '\x85', '\u2029', '\u2066', '\ufeff', '\ufdd0', '\u00a0'):
            with self.subTest(character=repr(character)):
                self.refused(plan(project='bad' + character + 'value'))
        self.refused(plan(features=[feature(locator='tests/bad\ud800.py')]))
        self.refused(plan(features=[feature(
            recorded_state={'status': 'recorded-pass',
                            'evidence': 'evidence/bad\ud800.json'})]))

    def test_refuses_unsupported_or_unproven_recorded_state(self):
        bad_states = [
            'unexercised',
            {'status': 'pass'},
            {'status': 'verified'},
            {'status': 'recorded-pass'},
            {'status': 'recorded-pass', 'evidence': None},
            {'status': 'recorded-pass', 'evidence': ''},
            {'status': 'recorded-pass', 'evidence': '../escape.json'},
            {'status': 'recorded-pass', 'evidence': '/abs.json'},
            {'status': 'recorded-pass', 'evidence': 'evidence/run.json', 'note': 'x'},
            {'status': 'recorded-pass', 'evidence': 'evidence/run.json', 'approved': True},
            {'status': 'recorded-fail', 'evidence': None},
            {'status': 'unexercised', 'evidence': 'evidence/run.json'},
            {'status': 'unexercised', 'evidence': '../run.json'},
            {'status': None, 'evidence': None},
            {'status': 'recorded-blocked', 'evidence': True},
        ]
        for state in bad_states:
            with self.subTest(state=state):
                self.refused(plan(features=[feature(recorded_state=state)]))

    def test_never_writes_or_executes_and_does_not_discover_files(self):
        # The locator points at a script that would create a marker if imported
        # or executed, and at a path that does not exist. Neither is inspected.
        marker = self.dir / 'executed.marker'
        trap = self.dir / 'trap.py'
        trap.write_text(
            f'from pathlib import Path\nPath({str(marker)!r}).write_text("executed")\nraise SystemExit(99)\n',
            encoding='utf-8',
        )
        (self.dir / 'sentinel.txt').write_text('unchanged\n', encoding='utf-8')
        data = plan(features=[
            feature('trap-locator', locator='trap.py'),
            feature('missing-locator', locator='scripts/does-not-exist.py'),
        ])
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        before = sorted(str(path.relative_to(self.dir)) for path in self.dir.rglob('*'))
        result = self.run_cli(data, cwd=self.dir, env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        pages = json.loads(result.stdout)
        self.assertEqual(4, len(pages))
        self.assertIn('`scripts/does-not-exist.py`', pages['verification/features/missing-locator.md'])
        self.assertIn('`trap.py`', pages['verification/features/trap-locator.md'])
        self.assertFalse(marker.exists())
        self.assertFalse((self.dir / 'verification').exists())
        self.assertEqual('unchanged\n', (self.dir / 'sentinel.txt').read_text(encoding='utf-8'))
        after = sorted(str(path.relative_to(self.dir)) for path in self.dir.rglob('*'))
        self.assertEqual(set(before) | {'plan.json'}, set(after))
        self.assertEqual(data, json.loads(self.plan_path.read_text(encoding='utf-8')))

    def test_refuses_missing_unreadable_and_oversized_plan_files(self):
        missing = self.dir / 'missing.json'
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.verification_runbook', '--plan', str(missing)],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(2, result.returncode)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified', result.stderr)

        oversized = self.dir / 'oversized.json'
        oversized.write_text(' ' * (64 * 1024 + 1), encoding='utf-8')
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'scripts.verification_runbook', '--plan', str(oversized)],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(2, result.returncode)
        self.assertEqual('', result.stdout)
        self.assertIn('not verified', result.stderr)


if __name__ == '__main__':
    unittest.main()
