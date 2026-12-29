"""Measure explicitly supplied drafts without choosing or admitting a route."""
from engine.policy import PolicyError
from engine.state import Brief

SCHEMA = 'orchestra.brief-preview.v1'
INPUT_LIMIT = 256 * 1024


def unavailable(reason, *, row=None):
    report = {'schema': SCHEMA, 'status': 'not_verified', 'reason': reason}
    if row is not None:
        report['row'] = row
    return report


def measure(payload):
    if (type(payload) is not dict or payload.keys() != {'tasks'}
            or type(payload['tasks']) is not list or not 1 <= len(payload['tasks']) <= 12):
        return unavailable('invalid_tasks_envelope')
    measurements = []
    for row, task in enumerate(payload['tasks'], 1):
        if type(task) is not dict or 'index' in task:
            return unavailable('invalid_task', row=row)
        try:
            brief = Brief.parse(task)
        except PolicyError:
            return unavailable('invalid_task', row=row)
        measurements.append({'row': row, 'brief_bytes': brief.utf8_bytes,
                             'required_context_tokens': brief.required_context_tokens,
                             'vision_required': brief.needs_vision})
    return {'schema': SCHEMA, 'status': 'measured', 'tasks': measurements}