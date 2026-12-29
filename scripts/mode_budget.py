"""Check a mode plan against read-set and worker-card word caps offline.

Counts words in local checkout files listed by the plan and in the supplied
worker card. Reports within/over against caller-supplied limits. It never
enforces a host mode, reads provider state, or spends tokens.
"""
import argparse
import json
from pathlib import Path
import re
import sys

from . import project_workflow as workflow


PLAN_SCHEMA = 'orchestra.mode-budget-plan.v1'
REPORT_SCHEMA = 'orchestra.mode-budget-report.v1'
MODE = re.compile(r'[a-z][a-z0-9_-]{0,31}')
MAX_PLAN_BYTES = 32 * 1024
MAX_READ_FILES = 32
MAX_FILE_BYTES = 64 * 1024
MAX_WORKER_CARD = 8000
MAX_LIMIT = 100_000


def _invalid(reason='invalid_mode_budget_plan'):
    raise workflow.PreviewUnavailable(reason)


def _limit(value):
    if type(value) is not int or isinstance(value, bool) or not 0 <= value <= MAX_LIMIT:
        _invalid()
    return value


def _relative_path(value):
    if (type(value) is not str or not 1 <= len(value) <= 240 or value.startswith(('/', '-'))
            or '\\' in value or '\x00' in value or value.strip() != value
            or not value.isprintable()):
        _invalid('invalid_read_path')
    parts = value.split('/')
    if any(part in ('', '.', '..') for part in parts):
        _invalid('invalid_read_path')
    return value


def _read_text(path, limit):
    try:
        if not path.is_file():
            raise workflow.PreviewUnavailable('read_unavailable')
        with path.open('rb') as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise workflow.PreviewUnavailable('read_too_large')
        return raw.decode('utf-8')
    except workflow.PreviewUnavailable:
        raise
    except (OSError, UnicodeError) as exc:
        raise workflow.PreviewUnavailable('read_unavailable') from exc


def check(raw, repo_root):
    """Return a bounded word-count report, or refuse malformed or escaping reads."""
    if type(raw) is not dict or raw.keys() != {'schema', 'mode', 'limits', 'read_set', 'worker_card'}:
        _invalid()
    if raw['schema'] != PLAN_SCHEMA:
        _invalid()
    mode = raw['mode']
    if type(mode) is not str or MODE.fullmatch(mode) is None:
        _invalid()
    limits = raw['limits']
    if type(limits) is not dict or limits.keys() != {'read_set_words', 'worker_card_words'}:
        _invalid()
    checked_limits = {name: _limit(limits[name]) for name in ('read_set_words', 'worker_card_words')}
    read_set = raw['read_set']
    if type(read_set) is not list or len(read_set) > MAX_READ_FILES:
        _invalid('invalid_read_path')
    paths = [_relative_path(item) for item in read_set]
    if len(set(paths)) != len(paths):
        _invalid('duplicate_read_path')
    card = raw['worker_card']
    if type(card) is not str or len(card) > MAX_WORKER_CARD or '\x00' in card:
        _invalid()
    try:
        root = Path(repo_root).resolve(strict=True)
    except OSError as exc:
        raise workflow.PreviewUnavailable('repo_unavailable') from exc
    if not root.is_dir():
        _invalid('repo_unavailable')

    read_rows, total_read = [], 0
    for item in paths:
        try:
            target = (root / item).resolve(strict=True)
        except OSError as exc:
            raise workflow.PreviewUnavailable('read_unavailable') from exc
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise workflow.PreviewUnavailable('read_outside_repo') from exc
        if not target.is_file():
            raise workflow.PreviewUnavailable('read_unavailable')
        text = _read_text(target, MAX_FILE_BYTES)
        words = len(text.split())
        total_read += words
        read_rows.append({'path': item, 'words': words})

    card_words = len(card.split())
    checks = [
        {'name': 'read_set_words', 'limit': checked_limits['read_set_words'], 'actual': total_read,
         'status': 'over' if total_read > checked_limits['read_set_words'] else 'within'},
        {'name': 'worker_card_words', 'limit': checked_limits['worker_card_words'], 'actual': card_words,
         'status': 'over' if card_words > checked_limits['worker_card_words'] else 'within'},
    ]
    return {
        'schema': REPORT_SCHEMA,
        'evidence': 'local_checkout_word_count',
        'mode': mode,
        'limits': checked_limits,
        'read_set': read_rows,
        'read_set_words': total_read,
        'worker_card_words': card_words,
        'checks': checks,
        'verdict': 'over' if any(check['status'] == 'over' for check in checks) else 'within',
        'limitations': [
            'Whitespace-delimited word counts only; not token counts, billing, or provider enforcement.',
            'Reads only the listed local checkout files; no host mode, provider call, or workflow transition is changed.',
            'A worker that ignores the plan is not stopped by this offline check.',
        ],
    }


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description='Check read-set and worker-card word caps offline.',
        epilog='Exit 0 writes a report (inspect verdict); exit 2 refuses unreadable, malformed, or escaping input.',
    )
    parser.add_argument('--plan', required=True, type=Path, help='UTF-8 JSON mode-budget plan')
    parser.add_argument('--repo', default='.', type=Path, help='checkout root for read-set paths (default: current directory)')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        raw = workflow._read_preview_input(args.plan, MAX_PLAN_BYTES)
        report = check(raw, args.repo)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
