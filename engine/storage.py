"""Shared errors and strict decoding for persisted Orchestra objects."""

import json


class Conflict(ValueError):
    """The stored revision changed; reload before retrying."""


class Refused(ValueError):
    """An Orchestra policy denied an operation."""


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate stored field.")
        result[key] = value
    return result


def _no_fractional_numbers(_value):
    # State writers use integers only; also reject NaN and overflowing exponents.
    raise ValueError("Unsupported stored number.")


def stored_object(raw, message):
    try:
        value = json.loads(raw, object_pairs_hook=_unique_fields,
                           parse_constant=_no_fractional_numbers, parse_float=_no_fractional_numbers)
        if type(value) is not dict:
            raise ValueError("Expected a stored object.")
        return value
    except (TypeError, ValueError, RecursionError):
        raise Refused(message) from None