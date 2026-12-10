from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True, slots=True)
class RiskRow:
    """One relative minute of the v2 risk table."""

    minute: int
    at_risk: int          # traces still in the risk set immediately before this minute
    recovered: int        # restorations observed at this minute
    censored: int         # cutoffs observed at this minute
    unrecovered: Fraction  # conditional proportion still unrecovered after this minute
    survival: Fraction    # product-limit proportion still unrecovered through this minute
    recovery: Fraction    # one minus survival, the cumulative recovery probability


@dataclass(frozen=True, slots=True)
class SurvivalCurve:
    size: int
    rows: tuple[RiskRow, ...]
