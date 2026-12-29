"""Report explicit host diagnostics from a fixture without reading live state.

The fixture keeps configured state, observed registration, and readback
unavailability separate. Only a configured, observed, available signal is
reported healthy; a stored policy or a vanished read is never inferred.
"""
import argparse
import json
from pathlib import Path
import re
import sys

from . import project_workflow as workflow


INPUT_SCHEMA = 'orchestra.host-diagnostics-fixture.v1'
REPORT_SCHEMA = 'orchestra.host-diagnostics.v1'
MAX_BYTES = 16 * 1024
MAX_SIGNALS = 16
SIGNAL_ID = re.compile(r'[a-z][a-z0-9-]{0,47}')
STATUSES = ('healthy', 'not_configured', 'unobserved', 'unavailable')


def _text(value, limit=128):
    return (type(value) is str and 0 < len(value) <= limit and value.strip() == value
            and all(ord(ch) >= 32 and ord(ch) != 127 for ch in value))


def diagnose(raw):
    if type(raw) is not dict or raw.keys() != {'schema', 'target', 'signals'}:
        raise workflow.PreviewUnavailable('invalid_host_diagnostics_fixture')
    if raw['schema'] != INPUT_SCHEMA or not _text(raw['target']):
        raise workflow.PreviewUnavailable('invalid_host_diagnostics_fixture')
    signals = raw['signals']
    if type(signals) is not list or not 1 <= len(signals) <= MAX_SIGNALS:
        raise workflow.PreviewUnavailable('invalid_host_diagnostics_fixture')
    seen = set()
    reported = []
    healthy = True
    for signal in signals:
        if type(signal) is not dict or signal.keys() != {'id', 'configured', 'observed', 'unavailable'}:
            raise workflow.PreviewUnavailable('invalid_host_diagnostics_fixture')
        identifier = signal['id']
        configured, observed, unavailable = signal['configured'], signal['observed'], signal['unavailable']
        if (type(identifier) is not str or SIGNAL_ID.fullmatch(identifier) is None or identifier in seen
                or type(configured) is not bool or type(unavailable) is not bool
                or (unavailable and observed is not None)
                or (not unavailable and type(observed) is not bool)):
            raise workflow.PreviewUnavailable('invalid_host_diagnostics_fixture')
        if unavailable:
            status = 'unavailable'
        elif not configured:
            status = 'not_configured'
        elif observed:
            status = 'healthy'
        else:
            status = 'unobserved'
        healthy = healthy and status == 'healthy'
        seen.add(identifier)
        reported.append({'id': identifier, 'configured': configured, 'observed': observed,
                         'unavailable': unavailable, 'status': status})
    return {'schema': REPORT_SCHEMA, 'target': raw['target'], 'signals': reported, 'healthy': healthy}


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description='Report configured, observed, and unavailable host signals from an explicit fixture.',
    )
    parser.add_argument('--fixture', required=True, type=Path, help='UTF-8 JSON fixture file')
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        raw = workflow._read_preview_input(args.fixture, MAX_BYTES)
        report = diagnose(raw)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
