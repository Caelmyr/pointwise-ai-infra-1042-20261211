"""Version 2 product-limit recovery contract.

Each trace enters its risk set at relative minute zero, where the relative
elapsed time is ``stop - fault`` measured from that trace's own outage start.
At every occupied relative minute the traces restored or censored there are
still part of that minute's risk set: the conditional unrecovered proportion
is ``(at_risk - recovered) / at_risk`` and both groups leave the risk set only
after the minute settles. Minutes without a recovery cannot lower the
unrecovered proportion because a censor-only minute contributes a factor of
one. Censored traces are removed rather than treated as permanently
unrecovered.
"""

from collections import Counter
from fractions import Fraction

from ..common import Invalid, natural
from ..scopes.service import pair, ratio
from ..traces.contracts import MAX_MINUTE
from .contracts import RiskRow, SurvivalCurve


def assemble(traces):
    events, censors = Counter(), Counter()
    for record in traces:
        target = events if record.restored else censors
        target[record.elapsed] += 1
    size = sum(events.values()) + sum(censors.values())
    risk = size
    survival = Fraction(1)
    rows = []
    for minute in sorted(events.keys() | censors.keys()):
        recovered, cutoff = events[minute], censors[minute]
        unrecovered = Fraction(risk - recovered, risk)
        survival *= unrecovered
        rows.append(RiskRow(minute, risk, recovered, cutoff, unrecovered, survival, 1 - survival))
        risk -= recovered + cutoff
    return SurvivalCurve(size, tuple(rows))


def data(curve):
    """Exact fractions are retained for every row of the risk table."""

    return {'size': curve.size, 'rows': [
        {'minute': row.minute, 'at_risk': row.at_risk, 'recovered': row.recovered,
         'censored': row.censored, 'unrecovered': pair(row.unrecovered),
         'survival': pair(row.survival), 'recovery': pair(row.recovery)}
        for row in curve.rows
    ]}


def restore(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get('rows'), list):
        raise Invalid('v2 curve must carry a risk table')
    size = natural(raw['size'], 'curve size', 0, 1 << 30)
    risk, survival = size, Fraction(1)
    last_minute = -1
    rows = []
    for point in raw['rows']:
        if not isinstance(point, dict):
            raise Invalid('v2 risk row must be an object')
        minute = natural(point['minute'], 'relative minute', last_minute + 1, MAX_MINUTE)
        at_risk = natural(point['at_risk'], 'at risk', 1, risk)
        recovered = natural(point['recovered'], 'recovered', 0, at_risk)
        censored = natural(point['censored'], 'censored', 0, at_risk - recovered)
        if at_risk != risk or recovered + censored == 0:
            raise Invalid('v2 risk table is structurally inconsistent')
        unrecovered = ratio(point['unrecovered'])
        if unrecovered != Fraction(risk - recovered, risk):
            raise Invalid('v2 conditional unrecovered fraction disagrees with the risk set')
        survival *= unrecovered
        observed_survival = ratio(point['survival'])
        observed_recovery = ratio(point['recovery'])
        if observed_survival != survival or observed_recovery != 1 - survival:
            raise Invalid('v2 product-limit fractions disagree with the risk table')
        rows.append(RiskRow(minute, risk, recovered, censored, unrecovered, survival, 1 - survival))
        risk -= recovered + censored
        last_minute = minute
    if risk:
        raise Invalid('v2 curve does not account for all observations')
    return SurvivalCurve(size, tuple(rows))


def recovery_at(curve, deadline):
    """Cumulative recovery probability at an inclusive relative deadline."""

    current = Fraction(0)
    for row in curve.rows:
        if row.minute > deadline:
            break
        current = row.recovery
    return current


def survival_at(curve, deadline):
    current = Fraction(1)
    for row in curve.rows:
        if row.minute > deadline:
            break
        current = row.survival
    return current
