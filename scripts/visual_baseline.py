"""Record and compare byte-exact visual baselines with an explicit renderer.

A matching image only establishes parity for the recorded renderer identity,
viewport, fonts, and theme. Browser output cannot attest to native Electron
acceptance, and this tool neither captures screenshots nor launches a renderer.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile

from . import lane_check
from . import project_workflow as workflow


SCHEMA = 'orchestra.visual-baseline.v1'
REPORT_SCHEMA = 'orchestra.visual-baseline-report.v1'
MAX_MANIFEST_BYTES = 64 * 1024
MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_STATES = 16
STATE_ID = re.compile(r'[a-z][a-z0-9-]{0,47}')
VIEWPORT = re.compile(r'[1-9][0-9]{1,4}x[1-9][0-9]{1,4}')
SHA256 = re.compile(r'[0-9a-f]{64}')
RENDERER_FIELDS = {'name', 'version', 'platform', 'viewport', 'fonts', 'theme', 'device_scale_factor'}
STATE_FIELDS = {'id', 'file', 'sha256', 'width', 'height'}


def _text(value, limit=120):
    return (type(value) is str and 0 < len(value) <= limit and value.strip() == value
            and all(ord(ch) >= 32 and ord(ch) != 127 for ch in value))


def _renderer(raw):
    if (type(raw) is not dict or set(raw) != RENDERER_FIELDS
            or any(not _text(raw[key]) for key in RENDERER_FIELDS - {'device_scale_factor', 'viewport'})
            or type(raw['viewport']) is not str or VIEWPORT.fullmatch(raw['viewport']) is None):
        raise workflow.PreviewUnavailable('invalid_renderer_identity')
    scale = raw['device_scale_factor']
    if type(scale) not in (int, float) or not 0 < scale <= 8:
        raise workflow.PreviewUnavailable('invalid_renderer_identity')
    return raw


def _image(path):
    try:
        if not path.is_file():
            raise workflow.PreviewUnavailable('image_unavailable')
        raw = path.read_bytes()
    except workflow.PreviewUnavailable:
        raise
    except OSError as exc:
        raise workflow.PreviewUnavailable('image_unavailable') from exc
    if (len(raw) > MAX_IMAGE_BYTES or len(raw) < 33 or raw[:8] != b'\x89PNG\r\n\x1a\n'
            or raw[8:12] != b'\x00\x00\x00\r' or raw[12:16] != b'IHDR'):
        raise workflow.PreviewUnavailable('invalid_png')
    width, height = struct.unpack('>II', raw[16:24])
    if not (1 <= width <= 100000 and 1 <= height <= 100000):
        raise workflow.PreviewUnavailable('invalid_png')
    return raw, width, height


def _state_file(value):
    if not _text(value, 400) or not value.lower().endswith('.png') or not lane_check._exact_path(value):
        raise workflow.PreviewUnavailable('invalid_state_file')
    return value


def _manifest(raw):
    if type(raw) is not dict or raw.keys() != {'schema', 'renderer', 'states'} or raw['schema'] != SCHEMA:
        raise workflow.PreviewUnavailable('invalid_visual_baseline')
    renderer = _renderer(raw['renderer'])
    states = raw['states']
    if type(states) is not list or not 1 <= len(states) <= MAX_STATES:
        raise workflow.PreviewUnavailable('invalid_visual_baseline')
    seen = set()
    result = []
    for row in states:
        if type(row) is not dict or set(row) != STATE_FIELDS:
            raise workflow.PreviewUnavailable('invalid_visual_baseline')
        identifier, filename, digest = row['id'], row['file'], row['sha256']
        if (type(identifier) is not str or STATE_ID.fullmatch(identifier) is None or identifier in seen
                or type(filename) is not str or type(digest) is not str or SHA256.fullmatch(digest) is None
                or type(row['width']) is not int or type(row['height']) is not int
                or not 1 <= row['width'] <= 100000 or not 1 <= row['height'] <= 100000):
            raise workflow.PreviewUnavailable('invalid_visual_baseline')
        _state_file(filename)
        seen.add(identifier)
        result.append(dict(row))
    return renderer, result


def _compare(manifest_path, candidate_dir, renderer_path):
    raw = workflow._read_preview_input(manifest_path, MAX_MANIFEST_BYTES)
    renderer, states = _manifest(raw)
    observed_renderer = _renderer(workflow._read_preview_input(renderer_path, MAX_MANIFEST_BYTES))
    if observed_renderer != renderer:
        raise workflow.PreviewUnavailable('renderer_identity_mismatch')
    if not candidate_dir.is_dir():
        raise workflow.PreviewUnavailable('candidate_unavailable')
    baseline_dir = manifest_path.parent
    for row in states:
        image, width, height = _image(baseline_dir / row['file'])
        if hashlib.sha256(image).hexdigest() != row['sha256'] or (width, height) != (row['width'], row['height']):
            raise workflow.PreviewUnavailable('baseline_image_mismatch')
    report = {'schema': REPORT_SCHEMA, 'renderer': renderer, 'baseline': str(manifest_path),
              'candidate': str(candidate_dir), 'matches': True, 'states': []}
    for row in states:
        candidate = candidate_dir / row['file']
        observed_digest = observed_width = observed_height = None
        if not candidate.is_file():
            status = 'missing'
        else:
            image, observed_width, observed_height = _image(candidate)
            observed_digest = hashlib.sha256(image).hexdigest()
            status = 'match' if observed_digest == row['sha256'] else 'differs'
        report['matches'] = report['matches'] and status == 'match'
        report['states'].append({'id': row['id'], 'file': row['file'], 'status': status,
                                 'expected_sha256': row['sha256'], 'observed_sha256': observed_digest,
                                 'expected_width': row['width'], 'expected_height': row['height'],
                                 'observed_width': observed_width, 'observed_height': observed_height})
    return report


def _record(args):
    renderer = _renderer(workflow._read_preview_input(args.renderer, MAX_MANIFEST_BYTES))
    if not args.state_dir.is_dir():
        raise workflow.PreviewUnavailable('state_directory_unavailable')
    if not args.state:
        raise workflow.PreviewUnavailable('missing_state')
    states = []
    seen = set()
    for spec in args.state:
        identifier, sep, filename = spec.partition('=')
        if not sep or STATE_ID.fullmatch(identifier) is None or identifier in seen:
            raise workflow.PreviewUnavailable('invalid_state')
        _state_file(filename)
        image, width, height = _image(args.state_dir / filename)
        seen.add(identifier)
        states.append({'id': identifier, 'file': filename,
                       'sha256': hashlib.sha256(image).hexdigest(), 'width': width, 'height': height})
    manifest = {'schema': SCHEMA, 'renderer': renderer, 'states': states}
    try:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix='.visual-baseline-', suffix='.tmp', dir=args.manifest.parent)
        try:
            with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as stream:
                stream.write(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
            os.replace(temporary, args.manifest)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise workflow.PreviewUnavailable('manifest_unavailable') from exc
    return manifest


def _parse_args(argv):
    parser = argparse.ArgumentParser(description='Record or compare a byte-exact visual baseline.')
    commands = parser.add_subparsers(dest='action', required=True)
    record = commands.add_parser('record', help='Record an explicit renderer identity and PNG baseline')
    record.add_argument('--manifest', required=True, type=Path)
    record.add_argument('--renderer', required=True, type=Path)
    record.add_argument('--state-dir', required=True, type=Path)
    record.add_argument('--state', action='append', default=[], metavar='ID=FILE')
    compare = commands.add_parser('compare', help='Compare candidate PNGs with a baseline')
    compare.add_argument('--baseline', required=True, type=Path)
    compare.add_argument('--candidate-dir', required=True, type=Path)
    compare.add_argument('--renderer', required=True, type=Path)
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    try:
        if args.action == 'record':
            result = _record(args)
        else:
            result = _compare(args.baseline, args.candidate_dir, args.renderer)
    except workflow.PreviewUnavailable as exc:
        print(f'not verified: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    if args.action == 'compare' and not result['matches']:
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
