from collections import Counter
from fractions import Fraction

from ..common import Invalid, code, codes, digest, expect_dict, natural
from ..traces.contracts import MAX_MINUTE, Trace
from .contracts import MAX_DEPOTS, PURPOSES, Scope


def ratio(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise Invalid('ratio must be a numerator and denominator')
    numerator, denominator = value
    if (type(numerator) is not int or type(denominator) is not int or denominator < 1
            or not 0 <= numerator <= denominator):
        raise Invalid('ratio must be between zero and one')
    return Fraction(numerator, denominator)


def pair(value):
    return [value.numerator, value.denominator]


def read(raw):
    value = expect_dict(raw, 'scope')
    name = code(value.get('scope'), 'scope')
    depots = frozenset(codes(value.get('depots'), 'depot', MAX_DEPOTS))
    purpose = value.get('purpose')
    if purpose not in PURPOSES:
        raise Invalid('unknown clearance purpose')
    deadline = natural(value.get('deadline'), 'deadline', 0, MAX_MINUTE)
    floor = ratio(value.get('floor'))
    minimum = natural(value.get('minimum', 3), 'minimum size', 3, 10000)
    return Scope(name, depots, purpose, deadline, floor, minimum)


def data(scope):
    return {'scope': scope.code, 'depots': sorted(scope.depots), 'purpose': scope.purpose,
            'deadline': scope.deadline, 'floor': pair(scope.floor), 'minimum': scope.minimum}


def revision(scope):
    return digest(data(scope))


def members(scope, source):
    selected = [trace for trace in source if trace.depot in scope.depots]
    selected.sort(key=lambda trace: trace.code)
    return selected


def count_for(scope: Scope, collection: list[Trace]) -> dict:
    counts = Counter(trace.depot for trace in collection)
    present = set(counts) & scope.depots
    selected = sum(counts[depot] for depot in scope.depots)
    return {'scope': scope.code, 'revision': revision(scope), 'selected': selected,
            'minimum': scope.minimum, 'qualifies': selected >= scope.minimum,
            'depots_with_traces': sorted(present), 'silent_depots': sorted(scope.depots - present)}


def depot_summary(collection: list[Trace], scope: Scope | None) -> list[dict]:
    counters = {}
    for trace in collection:
        if scope is not None and trace.depot not in scope.depots:
            continue
        stats = counters.setdefault(trace.depot, Counter())
        stats['total'] += 1
        stats[trace.outcome] += 1
    return [{'depot': depot, 'total': value['total'], 'restored': value['restored'],
             'censored': value['censored']} for depot, value in sorted(counters.items())]


def enrollment_view(scopes, enrolled_depots):
    known = set(enrolled_depots)
    coverage = Counter()
    purposes = Counter()
    declarations = []
    for scope in scopes:
        purposes[scope.purpose] += 1
        coverage.update(scope.depots)
        declarations.append({'scope': scope.code, 'revision': revision(scope),
                             'configured_depots': len(scope.depots), 'deadline': scope.deadline,
                             'purpose': scope.purpose})
    return {'scopes': sorted(declarations, key=lambda entry: entry['scope']),
            'purposes': dict(sorted(purposes.items())), 'unassigned': sorted(known - coverage.keys()),
            'depots': [{'depot': depot, 'scope_count': coverage[depot]} for depot in sorted(known)]}


def select_for_purpose(scopes, purpose):
    if purpose not in PURPOSES:
        raise Invalid('unknown clearance purpose')
    candidates = [scope for scope in scopes if scope.purpose == purpose]
    return [data(scope) | {'revision': revision(scope)} for scope in sorted(candidates, key=lambda item: item.code)]


def validate_depots(scope: Scope, enrolled_depots) -> None:
    unknown = scope.depots - set(enrolled_depots)
    if unknown:
        raise Invalid(f'scope includes unenrolled depots: {sorted(unknown)}')


def structural_change(before, after):
    if before.code != after.code:
        raise Invalid('scope revisions belong to different names')
    return {'scope': before.code, 'from': revision(before), 'to': revision(after),
            'add_depots': sorted(after.depots - before.depots),
            'remove_depots': sorted(before.depots - after.depots),
            'deadline_change': after.deadline - before.deadline,
            'size_floor_change': after.minimum - before.minimum,
            'purpose_changed': before.purpose != after.purpose,
            'rate_floor_before': pair(before.floor), 'rate_floor_after': pair(after.floor)}


def coverage_over_time(scope, collection, raw_cutoffs):
    if not isinstance(raw_cutoffs, list) or not 1 <= len(raw_cutoffs) <= 100:
        raise Invalid('coverage cutoffs require a nonempty bounded list')
    boundaries = [natural(item, 'coverage cutoff', 0, 10_000_000) for item in raw_cutoffs]
    if sorted(set(boundaries)) != boundaries:
        raise Invalid('coverage cutoffs must be unique and increasing')
    ordered = sorted(members(scope, collection), key=lambda trace: (trace.stop, trace.code))
    restored = 0
    position = 0
    recorded = []
    seen_depots = set()
    ready_at = None
    for cutoff in boundaries:
        while position < len(ordered) and ordered[position].stop <= cutoff:
            current = ordered[position]
            if current.restored:
                restored += 1
            seen_depots.add(current.depot)
            position += 1
            if position == scope.minimum:
                ready_at = current.stop
        recorded.append({'clock_cutoff': cutoff, 'observed': position, 'restored': restored,
                         'censored': position - restored, 'depot_count': len(seen_depots),
                         'remaining_to_minimum': max(0, scope.minimum - position)})
    return {'scope': scope.code, 'earliest_ready_clock': ready_at, 'coverage': recorded}


def roster_report(options, collection):
    by_depot = {}
    for scope in options:
        for depot in scope.depots:
            by_depot.setdefault(depot, []).append(scope)
    observed_counts = Counter(trace.depot for trace in collection)
    selected_counts = Counter()
    unassigned = 0
    for depot, observations in observed_counts.items():
        if depot not in by_depot:
            unassigned += observations
            continue
        for scope in by_depot[depot]:
            selected_counts[scope.code] += observations
    return {'unassigned_traces': unassigned, 'cohorts': [
        {'scope': scope.code, 'purpose': scope.purpose, 'observed': selected_counts[scope.code],
         'missing_for_minimum': max(0, scope.minimum - selected_counts[scope.code])}
        for scope in sorted(options, key=lambda item: item.code)
    ]}
