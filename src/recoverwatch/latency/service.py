from collections import Counter
from fractions import Fraction
from statistics import median_low

from ..common import Invalid, natural
from ..scopes.service import pair, ratio
from ..traces.contracts import MAX_MINUTE
from .contracts import Bin, Curve


def assemble(traces):
    events, censors = Counter(), Counter()
    for record in traces:
        result = events if record.restored else censors
        result[record.elapsed] += 1
    size = sum(events.values()) + sum(censors.values())
    risk = size
    recovered = 0
    entries = []
    for elapsed in sorted(events.keys() | censors.keys()):
        recovered += events[elapsed]
        entries.append(Bin(elapsed, risk, events[elapsed], censors[elapsed], Fraction(recovered, size)))
        risk -= events[elapsed] + censors[elapsed]
    return Curve(size, tuple(entries))


def recovery_at(curve, deadline):
    current = Fraction(0)
    for segment in curve.bins:
        if segment.elapsed > deadline:
            break
        current = segment.recovery
    return current


def data(curve):
    return {'size': curve.size, 'bins': [
        {'elapsed': bin_.elapsed, 'at_risk': bin_.at_risk, 'events': bin_.events,
         'censored': bin_.censors, 'recovery': pair(bin_.recovery)} for bin_ in curve.bins
    ]}


def restore(raw):
    size = natural(raw['size'], 'curve size', 0, 1 << 30)
    risk = size
    last_time = -1
    last_recovery = Fraction(0)
    bins = []
    for point in raw['bins']:
        current = natural(point['elapsed'], 'elapsed', last_time + 1, MAX_MINUTE)
        seen = natural(point['at_risk'], 'at risk', 1, risk)
        events = natural(point['events'], 'events', 0, risk)
        censors = natural(point['censored'], 'censored', 0, risk - events)
        value = ratio(point['recovery'])
        if seen != risk or events + censors == 0 or value < last_recovery:
            raise Invalid('curve table is structurally inconsistent')
        bins.append(Bin(current, risk, events, censors, value))
        risk -= events + censors
        last_time, last_recovery = current, value
    if risk:
        raise Invalid('curve does not account for all observations')
    return Curve(size, tuple(bins))


def first_reaching(curve, minimum):
    for segment in curve.bins:
        if segment.recovery >= minimum:
            return segment.elapsed
    return None


def span(curve, start, end):
    start = natural(start, 'window start', 0, MAX_MINUTE)
    end = natural(end, 'window end', start, MAX_MINUTE)
    touched = [segment for segment in curve.bins if start <= segment.elapsed <= end]
    return {'window': [start, end], 'events': sum(segment.events for segment in touched),
            'censored': sum(segment.censors for segment in touched),
            'start_risk': curve.size - sum(segment.events + segment.censors for segment in curve.bins
                                           if segment.elapsed < start),
            'end_recovery': pair(recovery_at(curve, end))}


def quantiles(curve, probabilities):
    if not isinstance(probabilities, list) or len(probabilities) > 100:
        raise Invalid('probabilities must be a bounded list')
    values = [ratio(level) for level in probabilities]
    if len(set(values)) != len(values):
        raise Invalid('duplicate quantile requested')
    if sorted(values) != values:
        raise Invalid('requested quantiles must be increasing')
    result = []
    index = 0
    for value in values:
        while index < len(curve.bins) and curve.bins[index].recovery < value:
            index += 1
        elapsed = None if index == len(curve.bins) else curve.bins[index].elapsed
        result.append({'level': pair(value), 'minutes': elapsed})
    return result


def compare(before, after, horizons):
    if not isinstance(horizons, list) or not 1 <= len(horizons) <= 200:
        raise Invalid('horizons must be a nonempty bounded list')
    minutes = [natural(value, 'horizon', 0, MAX_MINUTE) for value in horizons]
    if sorted(set(minutes)) != minutes:
        raise Invalid('horizons must be unique and increasing')
    indicators = []
    for minute in minutes:
        past, future = recovery_at(before, minute), recovery_at(after, minute)
        delta = future - past
        indicators.append({'minute': minute, 'before': pair(past), 'after': pair(future),
                           'difference': pair(delta)})
    peak = max(indicators, key=lambda item: abs(Fraction(*item['difference'])))
    return {'before_size': before.size, 'after_size': after.size, 'points': indicators,
            'largest_change': peak['minute']}


def overview(curve):
    if not curve.bins:
        return {'size': 0, 'events': 0, 'censored': 0, 'median_observed_minute': None, 'terminal': None}
    middle = (curve.size + 1) // 2
    median = next(segment.elapsed for segment in curve.bins
                  if curve.size - segment.at_risk + segment.events + segment.censors >= middle)
    terminal = curve.bins[-1]
    occupied = [segment.elapsed for segment in curve.bins]
    return {'size': curve.size, 'events': sum(segment.events for segment in curve.bins),
            'censored': sum(segment.censors for segment in curve.bins), 'median_observed_minute': median,
            'middle_occupied_minute': median_low(occupied), 'terminal': terminal.elapsed,
            'recovery': pair(terminal.recovery)}


def exposure(curve, horizon):
    end = natural(horizon, 'measurement horizon', 0, MAX_MINUTE)
    minutes = 0
    previous = 0
    at_risk = curve.size
    recovered = Fraction(0)
    area = Fraction(0)
    for segment in curve.bins:
        if segment.elapsed > end:
            break
        width = segment.elapsed - previous
        minutes += width * at_risk
        area += width * recovered
        at_risk -= segment.events + segment.censors
        recovered = segment.recovery
        previous = segment.elapsed
    minutes += (end - previous) * at_risk
    area += (end - previous) * recovered
    return {'horizon': end, 'observed_risk_minutes': minutes, 'risk_after_horizon': at_risk,
            'recovery_area': pair(area), 'average_recovery': None if not end else pair(area / end)}


def minute_bins(curve, grid):
    if not isinstance(grid, list) or not 2 <= len(grid) <= 100:
        raise Invalid('bin boundaries require between two and 100 values')
    boundaries = [natural(item, 'bin boundary', 0, MAX_MINUTE + 1) for item in grid]
    if sorted(set(boundaries)) != boundaries:
        raise Invalid('bin boundaries must be unique and increasing')
    series = []
    index = 0
    for start, end in zip(boundaries, boundaries[1:]):
        while index < len(curve.bins) and curve.bins[index].elapsed < start:
            index += 1
        joined = Counter()
        while index < len(curve.bins) and curve.bins[index].elapsed < end:
            segment = curve.bins[index]
            joined['events'] += segment.events
            joined['censored'] += segment.censors
            index += 1
        series.append({'from': start, 'until': end, 'events': joined['events'], 'censored': joined['censored']})
    return {'size': curve.size, 'series': series}


def milestone_curve(curve, raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 200:
        raise Invalid('milestones must be a nonempty bounded list')
    ticks = [natural(minute, 'milestone', 0, MAX_MINUTE) for minute in raw]
    if ticks != sorted(set(ticks)):
        raise Invalid('milestones must be unique and increasing')
    points = []
    index = 0
    risk = curve.size
    prior = Fraction(0)
    for minute in ticks:
        cumulative_events = cumulative_censors = 0
        while index < len(curve.bins) and curve.bins[index].elapsed <= minute:
            segment = curve.bins[index]
            cumulative_events += segment.events
            cumulative_censors += segment.censors
            prior = segment.recovery
            index += 1
        risk -= cumulative_events + cumulative_censors
        points.append({'minute': minute, 'events_since_previous': cumulative_events,
                       'censored_since_previous': cumulative_censors, 'risk_after': risk,
                       'recovery': pair(prior)})
    return {'size': curve.size, 'points': points}
