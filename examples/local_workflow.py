"""Run a test-first Orchestra example in a temporary Git repository."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
PROJECT = [sys.executable, '-B', '-m', 'scripts.project_workflow']
BASE = "def greet(name):\n    return f'Hello, {name}!'\n"
EXAMPLES = {
    'feature': (
        'add a feature',
        "assert getattr(message, 'farewell', lambda name: None)('Ada') == 'Goodbye, Ada!', 'missing farewell'\n",
        'missing farewell',
        BASE + "\ndef farewell(name):\n    return f'Goodbye, {name}!'\n",
    ),
    'bugfix': (
        'fix a defect',
        "assert message.greet(' Ada ') == 'Hello, Ada!', 'name was not trimmed'\n",
        'name was not trimmed',
        "def greet(name):\n    return f'Hello, {name.strip()}!'\n",
    ),
}


class ExampleFailed(RuntimeError):
    pass


def _run(argv, cwd, env, *, expect=0):
    result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=20)
    if result.returncode != expect:
        raise ExampleFailed(f'expected exit {expect}, got {result.returncode}\n{result.stdout}{result.stderr}')
    return result


def run_example(kind, *, preview_json=False):
    intent, test, red_message, fixed = EXAMPLES[kind]

    def show(text, *, end='\n'):
        if not preview_json:
            print(text, end=end)

    with TemporaryDirectory(prefix='orchestra-playbook-') as temporary:
        home = Path(temporary)
        repo = home / 'worktree'
        repo.mkdir()
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith('GIT_')}
        env.update(HOME=str(home), USERPROFILE=str(home), XDG_CONFIG_HOME=str(home),
                   GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, PYTHONOPTIMIZE='')

        def project(*args, expect=0):
            return _run([*PROJECT, *args], ROOT, env, expect=expect)

        show(project('choose', '--task', intent).stdout, end='')
        _run(['git', 'init', '-q', '--template='], repo, env)
        _run(['git', 'config', 'core.autocrlf', 'false'], repo, env)
        source = repo / 'message.py'
        source.write_text(BASE, encoding='utf-8')
        _run(['git', 'add', '--', 'message.py'], repo, env)
        _run(['git', '-c', 'user.name=Orchestra Example', '-c', 'user.email=fixture@example.invalid',
              '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Example baseline'], repo, env)
        (repo / 'check.py').write_text("import message\nassert message.greet('Ada') == 'Hello, Ada!'\n" + test,
                                     encoding='utf-8')

        evidence = ('evidence', '--repo', str(repo), '--kind', 'test', '--bind-checkout', '--show-output',
                    '--', sys.executable, '-B', 'check.py')
        red = project(*evidence, expect=1)
        if f'AssertionError: {red_message}' not in red.stderr:
            raise ExampleFailed(f'The red check did not fail for the expected reason.\n{red.stderr}')
        show(f'Red: expected assertion failed ({red_message}).')
        source.write_text(fixed, encoding='utf-8')
        show(project('scope', '--repo', str(repo)).stdout, end='')
        green = project(*evidence)
        show('Green: same check passed.')

        red_path, green_path = home / 'red.json', home / 'green.json'
        red_path.write_text(red.stdout, encoding='utf-8')
        green_path.write_text(green.stdout, encoding='utf-8')
        preview = ('evidence-preview', '--repo', str(repo), '--record', str(red_path), '--record', str(green_path))
        report = project(*preview, '--json').stdout
        rows = json.loads(report)['records']
        if [(row['reported_verdict'], row['checkout_status']) for row in rows] != [('fail', 'stale'), ('pass', 'matches')]:
            raise ExampleFailed('The preview did not distinguish historical failure from the current pass.')
        if preview_json:
            return report
        print(project(*preview).stdout, end='')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('playbook', choices=tuple(EXAMPLES))
    parser.add_argument('--preview-json', action='store_true', help='Print only the verified evidence preview as JSON.')
    args = parser.parse_args()
    try:
        report = run_example(args.playbook, preview_json=args.preview_json)
    except (ExampleFailed, OSError, subprocess.TimeoutExpired) as exc:
        print(f'Example did not verify: {exc}', file=sys.stderr)
        return 2
    if args.preview_json:
        print(report, end='')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
