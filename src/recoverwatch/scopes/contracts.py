from dataclasses import dataclass
from fractions import Fraction

PURPOSES = ('canary', 'replay', 'commission')
MAX_DEPOTS = 100


@dataclass(frozen=True, slots=True)
class Scope:
    code: str
    depots: frozenset[str]
    purpose: str
    deadline: int
    floor: Fraction
    minimum: int
