"""Compare explicit route expectations against the production preview engine."""
from engine.policy import ALIAS, EFFORTS, MODEL, PROVIDER, PolicyError, valid_identifier
from engine.state import State

SCHEMA = 'orchestra.route-check.v1'
LIMIT = 64 * 1024
SIMULATION = 'literal_empty_ledger'
_MATCHED = ('configured', 'fallback')
_REFUSED = ('policy_disabled', 'provider_identity_conflict', 'batch_limit', 'brief_limit',
            'alias_not_in_role_chain', 'no_eligible_route')


def _valid_expectation(expected):
    if type(expected) is not dict or expected.keys() != {'reason', 'selected'}:
        return False
    reason, selected = expected['reason'], expected['selected']
    if reason in _REFUSED:
        return selected is None
    return (reason in _MATCHED and type(selected) is dict
            and selected.keys() == {'alias', 'provider', 'model', 'reasoning_effort'}
            and valid_identifier(selected['alias'], ALIAS)
            and valid_identifier(selected['provider'], PROVIDER)
            and valid_identifier(selected['model'], MODEL)
            and (selected['reasoning_effort'] is None or selected['reasoning_effort'] in EFFORTS))


def _batches(manifest):
    if (type(manifest) is not dict or manifest.keys() != {'schema', 'batches'} or manifest['schema'] != SCHEMA
            or type(manifest['batches']) is not list or not 1 <= len(manifest['batches']) <= 8):
        raise PolicyError('Expected a versioned route check with one to eight batches.')
    batches = manifest['batches']
    ids = set()
    for batch in batches:
        if (type(batch) is not dict or batch.keys() != {'id', 'rows'} or not valid_identifier(batch['id'], ALIAS)
                or batch['id'] in ids or type(batch['rows']) is not list or not 1 <= len(batch['rows']) <= 12):
            raise PolicyError('Expected distinct batch IDs and one to twelve ordered rows per batch.')
        ids.add(batch['id'])
        for row in batch['rows']:
            if type(row) is not dict or row.keys() != {'scenario', 'expect'} or not _valid_expectation(row['expect']):
                raise PolicyError('Each row must contain a scenario and an exact route or refusal expectation.')
    return batches


def evaluate(policy, manifest):
    """Reports only checked row count and specific expected/observed mismatches."""
    batches = _batches(manifest)
    predictions = State.rehearse_empty_ledger(policy, [[row['scenario'] for row in batch['rows']] for batch in batches])
    mismatches = []
    checked = 0
    for batch, rows in zip(batches, predictions, strict=True):
        for index, (row, prediction) in enumerate(zip(batch['rows'], rows, strict=True), 1):
            current = prediction['current']
            observed = {'reason': current['reason'], 'selected': current['selected']}
            checked += 1
            if observed != row['expect']:
                mismatches.append({'batch': batch['id'], 'row': index, 'expected': row['expect'], 'observed': observed})
    return {'schema': SCHEMA, 'status': 'fail' if mismatches else 'pass', 'observed': checked,
            'simulation': SIMULATION, 'mismatches': mismatches}
