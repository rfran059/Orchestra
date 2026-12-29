"""Render a plan-only verification runbook and feature map from a JSON spec.

The helper is strictly offline and declarative. It validates one caller-supplied
JSON plan, then prints a deterministic JSON map of relative Markdown paths to
page content on stdout. It never writes files, discovers a repository or
profile, executes a command, opens a locator, contacts a network, installs a
skill, or records approval. Every rendered page is marked plan-only; optional
recorded state is labeled operator-supplied and is never verified here.

Plan schema: orchestra.verification-runbook-plan.v1
    {
      "schema": "orchestra.verification-runbook-plan.v1",
      "project": "Project name",
      "runbook": {
        "launch":  {"summary": "...", "command": "...", "expected": "..."},
        "doctor":  {...}, "evidence": {...}, "cleanup": {...}
      },
      "features": [{
        "id": "safe-lowercase-id",
        "title": "...",
        "user_path": ["..."],
        "drive": ["..."],
        "subfeatures": ["..."],
        "gotchas": ["..."],
        "locator": "relative/check/path.py",
        "proof": "...",
        "recorded_state": {"status": "recorded-pass",
                           "evidence": "relative/evidence.json"}
      }]
    }

Output paths are verification/README.md, verification/features/README.md, and
verification/features/<id>.md. Plan text rejects controls, Unicode separators,
bidi/format characters, and lone surrogates. It is rendered as escaped Markdown
(including HTML and autolink syntax) everywhere except literal command blocks.
Stdout JSON is ASCII-escaped so legacy console encodings still print it. Exit 0
prints the map; exit 2 refuses malformed or unsafe input with an empty stdout
and a diagnostic on stderr.
"""
import argparse
import html
import json
from pathlib import Path
import re
import sys

from . import project_workflow as workflow


SCHEMA = 'orchestra.verification-runbook-plan.v1'
MAX_PLAN_BYTES = 64 * 1024
MAX_FEATURES = 32
MAX_STEPS = 10
MAX_SUBFEATURES = 12
MAX_GOTCHAS = 12
MAX_PATH_BYTES = 240
MAX_PATH_SEGMENTS = 16
RECORDED_STATES = ('unexercised', 'recorded-pass', 'recorded-fail', 'recorded-blocked')
RUNBOOK_SECTIONS = (
    ('launch', 'Launch'),
    ('doctor', 'Doctor'),
    ('evidence', 'Evidence'),
    ('cleanup', 'Cleanup'),
)
FEATURE_ID = re.compile(r'[a-z0-9][a-z0-9-]{0,47}')
PATH_SEGMENT = re.compile(r'[A-Za-z0-9._-]+')
WINDOWS_DEVICE = re.compile(
    r'(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])'
)
RUNBOOK_PATH = 'verification/README.md'
INDEX_PATH = 'verification/features/README.md'


def _invalid(reason='invalid_verification_runbook_plan'):
    raise workflow.PreviewUnavailable(reason)


def _text(value, limit):
    # isprintable rejects controls, Unicode line/paragraph separators,
    # bidi/format controls, private-use and unassigned characters. The encode
    # check refuses lone surrogates that cannot be written as UTF-8 or JSON.
    if (type(value) is not str or not 1 <= len(value) <= limit
            or value.strip() != value or not value.isprintable()):
        _invalid('invalid_verification_runbook_plan')
    try:
        value.encode('utf-8')
    except UnicodeError as exc:
        raise workflow.PreviewUnavailable('invalid_verification_runbook_plan') from exc
    return value


def _text_list(values, limit, max_items, *, minimum=1):
    if type(values) is not list or not minimum <= len(values) <= max_items:
        _invalid('invalid_verification_runbook_plan')
    return [_text(value, limit) for value in values]


def _segment(part):
    return PATH_SEGMENT.fullmatch(part) is not None


def _safe_relative_path(value):
    if (type(value) is not str or not value or value.strip() != value
            or value.startswith('/')):
        _invalid('invalid_verification_runbook_path')
    try:
        size = len(value.encode('utf-8'))
    except UnicodeError as exc:
        raise workflow.PreviewUnavailable('invalid_verification_runbook_path') from exc
    if size > MAX_PATH_BYTES:
        _invalid('invalid_verification_runbook_path')
    parts = value.split('/')
    if len(parts) > MAX_PATH_SEGMENTS:
        _invalid('invalid_verification_runbook_path')
    for part in parts:
        if (not _segment(part) or part in ('.', '..')
                or part.endswith((' ', '.')) or part.casefold() == '.git'):
            _invalid('invalid_verification_runbook_path')
        if WINDOWS_DEVICE.fullmatch(part.partition('.')[0].rstrip().casefold()):
            _invalid('invalid_verification_runbook_path')
    return value


def _feature_id(value):
    if (type(value) is not str or FEATURE_ID.fullmatch(value) is None
            or value.casefold() == 'readme'
            or WINDOWS_DEVICE.fullmatch(value.casefold())):
        _invalid('invalid_verification_runbook_feature_id')
    return value


def _recipe(raw):
    if type(raw) is not dict or raw.keys() != {'summary', 'command', 'expected'}:
        _invalid('invalid_verification_runbook_recipe')
    return {
        'summary': _text(raw['summary'], 240),
        'command': _text(raw['command'], 400),
        'expected': _text(raw['expected'], 300),
    }


def _recorded_state(raw):
    if type(raw) is not dict or raw.keys() != {'status', 'evidence'}:
        _invalid('invalid_verification_runbook_recorded_state')
    status = raw['status']
    if type(status) is not str or status not in RECORDED_STATES:
        _invalid('invalid_verification_runbook_recorded_state')
    evidence = raw['evidence']
    if status == 'unexercised':
        if evidence is not None:
            _invalid('invalid_verification_runbook_recorded_state')
        return {'status': status, 'evidence': None}
    if evidence is None:
        _invalid('invalid_verification_runbook_recorded_state')
    return {'status': status, 'evidence': _safe_relative_path(evidence)}


def _feature(raw, seen):
    if type(raw) is not dict:
        _invalid('invalid_verification_runbook_feature')
    required = {'id', 'title', 'user_path', 'drive', 'subfeatures', 'gotchas', 'locator', 'proof'}
    if not required <= raw.keys() <= required | {'recorded_state'}:
        _invalid('invalid_verification_runbook_feature')
    identifier = _feature_id(raw['id'])
    if identifier in seen:
        _invalid('duplicate_verification_runbook_feature_id')
    seen.add(identifier)
    return {
        'id': identifier,
        'title': _text(raw['title'], 120),
        'user_path': _text_list(raw['user_path'], 300, MAX_STEPS),
        'drive': _text_list(raw['drive'], 300, MAX_STEPS),
        'subfeatures': _text_list(raw['subfeatures'], 200, MAX_SUBFEATURES, minimum=0),
        'gotchas': _text_list(raw['gotchas'], 240, MAX_GOTCHAS, minimum=0),
        'locator': _safe_relative_path(raw['locator']),
        'proof': _text(raw['proof'], 400),
        'recorded_state': (_recorded_state(raw['recorded_state'])
                           if 'recorded_state' in raw
                           else {'status': 'unexercised', 'evidence': None}),
    }


def _md(value):
    escaped = html.escape(value, quote=False)
    escaped = re.sub(r'([\\`*_\[\]~!|])', r'\\\1', escaped)
    # Neutralize GFM autolinks while preserving the displayed text.
    escaped = re.sub(r'(?i)\b(https?):(//)', r'\1\\:\2', escaped)
    escaped = re.sub(r'(?i)\b(www)\.', r'\1\\.', escaped)
    escaped = re.sub(r'@', r'\\@', escaped)
    return re.sub(r'^(\d*)([.)#+>-])', r'\1\\\2', escaped)


def _cell(value):
    return _md(value)


def _state_line(state):
    if state['status'] == 'unexercised':
        return ('**Recorded state:** `unexercised` — no runtime verification recorded. '
                '*(plan-only; operator verification required)*')
    return (f"**Recorded state:** `{state['status']}` — operator-supplied; not verified or "
            f"authenticated by this renderer. Evidence pointer: `{state['evidence']}`. "
            'This recorded state does not transfer proof or approval.')


def _counts(features):
    unexercised = sum(1 for item in features if item['recorded_state']['status'] == 'unexercised')
    return unexercised, len(features) - unexercised


def _recipe_section(title, recipe):
    return (
        f'## {title}\n\n'
        f"{_md(recipe['summary'])}\n\n"
        '**Command (operator-run; not executed by this renderer):**\n\n'
        f"    {recipe['command']}\n\n"
        f"**Expected:** {_md(recipe['expected'])}\n"
    )


def _runbook_page(project, runbook, features):
    unexercised, recorded = _counts(features)
    parts = [
        f'# {_md(project)} verification runbook\n\n'
        '> **Plan-only and unexercised.** This runbook was rendered offline from a\n'
        '> declarative spec. The renderer ran no commands, read no repository files,\n'
        '> contacted no network, and verified no behavior. It transfers no proof and\n'
        '> grants no approval. Runtime verification remains operator work.\n\n',
    ]
    for key, title in RUNBOOK_SECTIONS:
        parts.append(_recipe_section(title, runbook[key]) + '\n')
    parts.append(
        '## Feature map\n\n'
        f'{len(features)} feature page(s) are listed in '
        '[the feature index](features/README.md). '
        f'{unexercised} unexercised, {recorded} operator-recorded.\n\n'
        'Each feature page records the caller-supplied user path, driving steps, '
        'sub-features, gotchas, and explicit check locator/proof. Optional recorded '
        'state is operator-supplied: this renderer does not verify, authenticate, or '
        'transfer it as proof or approval.\n\n'
        '## Maintaining this runbook\n\n'
        'Rerender these pages from a revised spec instead of editing generated text in '
        'place. Any runtime verification, check result, or approval remains operator '
        'work and must be collected with the operator\'s own tools. This offline renderer '
        'runs no commands, performs no repository or profile discovery, installs nothing, '
        'and does not transfer authoritative proof or approvals.\n'
    )
    return ''.join(parts)


def _index_page(project, features):
    unexercised, recorded = _counts(features)
    rows = []
    for item in features:
        user_path = _cell(' → '.join(item['user_path']))
        rows.append(
            f"| [{_cell(item['title'])}]({item['id']}.md) | `{item['id']}` | {user_path} | "
            f"`{item['locator']}` | `{item['recorded_state']['status']}` |"
        )
    return (
        f'# {_md(project)} feature map\n\n'
        '> **Plan-only.** Rendered offline from a declarative spec. The renderer ran no '
        'commands, verified no behavior, and transfers no proof or approval. Runtime '
        'verification remains operator work.\n\n'
        '[Verification runbook](../README.md)\n\n'
        f'**Recorded state summary:** {unexercised} unexercised, {recorded} recorded '
        '(operator-supplied; not verified or authenticated by this renderer).\n\n'
        '| Feature | ID | User path | Check locator | Recorded state |\n'
        '| --- | --- | --- | --- | --- |\n'
        + '\n'.join(rows) + '\n'
    )


def _feature_page(project, item):
    user_path = '\n'.join(f'{number}. {_md(step)}'
                          for number, step in enumerate(item['user_path'], 1))
    drive = '\n'.join(f'{number}. {_md(step)}'
                      for number, step in enumerate(item['drive'], 1))
    subfeatures = ('\n'.join(f'- {_md(entry)}' for entry in item['subfeatures'])
                   if item['subfeatures']
                   else 'No sub-features were supplied in the plan.')
    gotchas = ('\n'.join(f'- {_md(entry)}' for entry in item['gotchas'])
               if item['gotchas']
               else 'No gotchas were supplied in the plan.')
    return (
        f"# {_md(item['title'])}\n\n"
        '> **Plan-only.** This feature page was rendered offline from a declarative spec. '
        'The renderer ran no commands, verified no behavior, and does not transfer proof '
        'or approval. Runtime verification remains operator work.\n\n'
        '[Runbook](../README.md) | [Feature index](README.md)\n\n'
        f"**Feature ID:** `{item['id']}`\n\n"
        f"{_state_line(item['recorded_state'])}\n\n"
        '## Sub-features\n\n'
        f'{subfeatures}\n\n'
        '## How to get to it (user POV)\n\n'
        f'{user_path}\n\n'
        '## Driving it\n\n'
        f'{drive}\n\n'
        '## Where the check lives\n\n'
        f"- **Locator:** `{item['locator']}`\n"
        f"- **Proof:** {_md(item['proof'])}\n\n"
        'The renderer did not open the locator or run the proof. Treat these as '
        'caller-declared pointers, not verified evidence.\n\n'
        '## Gotchas\n\n'
        f'{gotchas}\n\n'
        '## Maintenance\n\n'
        'Rerender this page from a revised spec when behavior, checks, or recorded state '
        'change. Any runtime verification remains operator work; this offline renderer runs '
        'no commands, performs no discovery, and does not transfer authoritative proof or '
        'approvals.\n'
    )


def render(raw):
    """Validate one declarative plan and return relative Markdown paths -> content."""
    if type(raw) is not dict or raw.keys() != {'schema', 'project', 'runbook', 'features'}:
        _invalid('invalid_verification_runbook_plan')
    if raw['schema'] != SCHEMA:
        _invalid('invalid_verification_runbook_plan')
    project = _text(raw['project'], 80)
    runbook = raw['runbook']
    if (type(runbook) is not dict
            or runbook.keys() != {key for key, _ in RUNBOOK_SECTIONS}):
        _invalid('invalid_verification_runbook_plan')
    checked_runbook = {key: _recipe(runbook[key]) for key, _ in RUNBOOK_SECTIONS}
    features = raw['features']
    if type(features) is not list or not 1 <= len(features) <= MAX_FEATURES:
        _invalid('invalid_verification_runbook_plan')
    seen = set()
    checked = [_feature(item, seen) for item in features]
    checked.sort(key=lambda item: item['id'])
    pages = {
        RUNBOOK_PATH: _runbook_page(project, checked_runbook, checked),
        INDEX_PATH: _index_page(project, checked),
    }
    for item in checked:
        pages[f"verification/features/{item['id']}.md"] = _feature_page(project, item)
    return pages


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description='Render a plan-only verification runbook and feature map map to stdout.',
        epilog='Exit 0 prints a JSON object of relative Markdown paths to content; '
               'exit 2 refuses malformed or unsafe input without writing anything.',
    )
    parser.add_argument('--plan', required=True, type=Path, help='UTF-8 JSON runbook plan')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        raw = workflow._read_preview_input(args.plan, MAX_PLAN_BYTES)
        pages = render(raw)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    # ASCII JSON stays printable on legacy Windows stdout encodings.
    print(json.dumps(pages, indent=2, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
