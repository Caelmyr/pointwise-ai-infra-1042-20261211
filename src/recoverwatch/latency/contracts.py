from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True, slots=True)
class Bin:
    elapsed: int
    at_risk: int
    events: int
    censors: int
    recovery: Fraction


@dataclass(frozen=True, slots=True)
class Curve:
    size: int
    bins: tuple[Bin, ...]
