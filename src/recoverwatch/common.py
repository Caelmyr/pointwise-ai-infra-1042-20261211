from hashlib import sha256
import json
import re


class Invalid(ValueError):
    pass


class Conflict(Invalid):
    pass


class Missing(Invalid):
    pass


def expect_dict(value, label):
    if not isinstance(value, dict):
        raise Invalid(f'{label} must be an object')
    return value


def code(value, label):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,39}', value):
        raise Invalid(f'invalid {label}')
    return value


def natural(value, label, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise Invalid(f'{label} must be an integer in [{lower}, {upper}]')
    return value


def codes(items, label, maximum=100):
    if not isinstance(items, list) or not 1 <= len(items) <= maximum:
        raise Invalid(f'{label} requires a nonempty bounded list')
    values = [code(item, label) for item in items]
    if len(set(values)) != len(values):
        raise Invalid(f'duplicate {label}')
    return values


def wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return sha256(wire(value).encode()).hexdigest()
