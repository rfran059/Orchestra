"""Report requirement references and optional explicit links, offline.

This is a reference matrix over the supplied files only. It does not inspect
Git history, run tests, or verify behavior.

With --explicit, put these declarations on their own lines in the spec:
    trace-link: R-001 CTRL-queue-refresh
    trace-exempt: R-002 | Verified separately by the operator
    trace-exempt: CTRL-decoration | No requirement governs decoration

Declare each control once on its own line in a test or source file, e.g.
    # trace-control: CTRL-queue-refresh
The marker can be bare or prefixed with #, //, or --. IDs are case-sensitive.
Each requirement and control needs a link or a nonblank exemption reason.
In explicit mode the link verdict sets status and the exit code; the old
mention findings remain available, with their own mention_status verdict.
"""
import argparse
import json
from pathlib import Path
import re
import sys

from . import project_workflow as workflow


SCHEMA = 'orchestra.requirement-trace.v1'
MAX_SPEC_BYTES = 64 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_REQUIREMENTS = 200
REQUIREMENT_ID = re.compile(r'R-\d{3}')
REQUIREMENT_LINE = re.compile(r'^\s*(?:[-*+]\s+)?(R-\d{3}):\s*(\S.*?)\s*$')
CONTROL_ID = re.compile(r'CTRL-[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
CONTROL_LINE = re.compile(r'^\s*(?:(?:#|//|--)\s*)?trace-control:(.*)$')
SKIP_DIRS = frozenset({'.git', 'node_modules', '__pycache__', '.venv', 'venv', 'dist', 'build'})


def _read_spec(path, explicit):
    try:
        if not path.is_file():
            raise workflow.PreviewUnavailable('spec_unavailable')
        raw = path.read_bytes()
        if len(raw) > MAX_SPEC_BYTES:
            raise workflow.PreviewUnavailable('spec_too_large')
        text = raw.decode('utf-8')
    except workflow.PreviewUnavailable:
        raise
    except (OSError, UnicodeError) as exc:
        raise workflow.PreviewUnavailable('spec_unavailable') from exc
    requirements = []
    seen = set()
    links, exemptions = [], {}
    for lineno, line in enumerate(text.splitlines(), 1):
        match = REQUIREMENT_LINE.match(line)
        if match:
            identifier, statement = match.groups()
            if identifier in seen or len(statement) > 500 or len(requirements) >= MAX_REQUIREMENTS:
                raise workflow.PreviewUnavailable('invalid_spec')
            seen.add(identifier)
            requirements.append((identifier, statement))
        elif explicit:
            _read_directive(line.strip(), lineno, links, exemptions)
    if not requirements:
        raise workflow.PreviewUnavailable('invalid_spec')
    return requirements, links, exemptions


def _read_directive(line, lineno, links, exemptions):
    directive, _, value = line.partition(':')
    if directive == 'trace-link':
        fields = value.split()
        if (len(fields) == 2 and REQUIREMENT_ID.fullmatch(fields[0])
                and CONTROL_ID.fullmatch(fields[1])):
            links.append(tuple(fields))
            return
    elif directive == 'trace-exempt':
        identifier, sep, reason = (part.strip() for part in value.partition('|'))
        if (sep and 0 < len(reason) <= 500 and identifier not in exemptions
                and (REQUIREMENT_ID.fullmatch(identifier) or CONTROL_ID.fullmatch(identifier))):
            exemptions[identifier] = reason
            return
    else:
        return
    raise workflow.PreviewUnavailable(f'invalid_trace_spec (line {lineno})')


def _files(root):
    if root.is_file():
        return [root]
    if not root.is_dir():
        raise workflow.PreviewUnavailable('trace_root_unavailable')
    files = []

    def walk(directory):
        for child in sorted(directory.iterdir()):
            if child.is_dir():
                if child.name not in SKIP_DIRS:
                    walk(child)
            elif child.is_file():
                files.append(child)

    walk(root)
    return files


def _references(root, controls):
    found = {}
    for path in _files(root):
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise workflow.PreviewUnavailable('trace_file_too_large')
            text = path.read_bytes().decode('utf-8')
        except workflow.PreviewUnavailable:
            raise
        except UnicodeError:
            continue
        except OSError as exc:
            raise workflow.PreviewUnavailable('trace_file_unreadable') from exc
        for identifier in set(REQUIREMENT_ID.findall(text)):
            found.setdefault(identifier, []).append(str(path))
        if controls is not None:
            for lineno, line in enumerate(text.splitlines(), 1):
                match = CONTROL_LINE.match(line)
                if not match:
                    continue
                identifier = match[1].strip()
                if not CONTROL_ID.fullmatch(identifier):
                    raise workflow.PreviewUnavailable(f'invalid_trace_control ({path}:{lineno})')
                location = (path.resolve(), lineno)
                controls.setdefault(identifier, {}).setdefault(location, str(path))
    return found


def _explicit_report(known, controls, links, exemptions):
    req_links = {req: [] for req in sorted(known)}
    ctrl_links = {ctrl: [] for ctrl in sorted(controls)}
    issues = []
    seen, duplicates = set(), set()
    for req, ctrl in sorted(links):
        link = (req, ctrl)
        if link in seen:
            if link not in duplicates:
                issues.append({'code': 'duplicate-link', 'requirement': req, 'control': ctrl})
                duplicates.add(link)
            continue
        seen.add(link)
        missing = [kind for kind, absent in (('requirement', req not in known),
                                             ('control', ctrl not in controls)) if absent]
        if missing:
            issues.append({'code': 'dangling-link', 'requirement': req, 'control': ctrl, 'missing': missing})
        else:
            req_links[req].append(ctrl)
            ctrl_links[ctrl].append(req)

    for identifier in sorted(exemptions):
        if identifier not in known and identifier not in controls:
            issues.append({'code': 'dangling-exemption', 'id': identifier})
        elif req_links.get(identifier) or ctrl_links.get(identifier):
            issues.append({'code': 'linked-exemption', 'id': identifier})

    for kind, index in (('requirement', req_links), ('control', ctrl_links)):
        for identifier, linked in index.items():
            if not linked and identifier not in exemptions:
                issues.append({'code': f'unlinked-{kind}', 'id': identifier})

    control_rows = []
    for identifier, linked in ctrl_links.items():
        locations = [{'path': stored, 'line': lineno}
                     for (_, lineno), stored in sorted(controls[identifier].items())]
        if len(locations) > 1:
            issues.append({'code': 'duplicate-control', 'id': identifier})
        control_rows.append({'id': identifier, 'requirements': linked, 'locations': locations,
                             'exemption': exemptions.get(identifier)})
    requirement_rows = [{'id': identifier, 'controls': linked, 'exemption': exemptions.get(identifier)}
                        for identifier, linked in req_links.items()]
    return {'status': 'fail' if issues else 'pass', 'requirements': requirement_rows,
            'controls': control_rows, 'issues': issues}


def trace(spec, test_roots, source_roots, *, explicit=False):
    requirements, links, exemptions = _read_spec(spec, explicit)
    known = {identifier for identifier, _ in requirements}
    tests, sources = {}, {}
    controls = {} if explicit else None
    for root in test_roots:
        for identifier, paths in _references(root, controls).items():
            tests.setdefault(identifier, []).extend(paths)
    for root in source_roots:
        for identifier, paths in _references(root, controls).items():
            sources.setdefault(identifier, []).extend(paths)
    rows = []
    failed = False
    for identifier, statement in requirements:
        row = {'id': identifier, 'text': statement,
               'tests': sorted(tests.get(identifier, [])), 'sources': sorted(sources.get(identifier, [])),
               'flags': []}
        if not row['tests']:
            row['flags'].append('no-test')
        if not row['sources']:
            row['flags'].append('no-code')
        failed = failed or bool(row['flags'])
        rows.append(row)
    orphans = [{'id': identifier, 'tests': sorted(tests.get(identifier, [])),
                'sources': sorted(sources.get(identifier, []))}
               for identifier in sorted((set(tests) | set(sources)) - known)]
    failed = failed or bool(orphans)
    report = {'schema': SCHEMA, 'status': 'fail' if failed else 'pass',
              'requirements': rows, 'orphans': orphans}
    if explicit:
        report['mention_status'] = report['status']
        report['explicit'] = _explicit_report(known, controls, links, exemptions)
        report['status'] = report['explicit']['status']
    return report


def _parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                     epilog='See the module docstring for examples. Neither mode verifies behavior.')
    parser.add_argument('--spec', required=True, type=Path, help='UTF-8 requirements file with R-NNN: lines')
    parser.add_argument('--test', required=True, action='append', type=Path, help='Test file or directory (repeatable)')
    parser.add_argument('--source', required=True, action='append', type=Path,
                        help='Source file or directory (repeatable)')
    parser.add_argument('--explicit', action='store_true',
                        help='Check spec trace-link/trace-exempt lines against trace-control markers; '
                             'report mentions separately')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        report = trace(args.spec, args.test, args.source, explicit=args.explicit)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report['status'] == 'pass' else 1


if __name__ == '__main__':
    raise SystemExit(main())
