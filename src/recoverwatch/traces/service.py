from collections import Counter

from ..common import Conflict, Invalid, code, digest, expect_dict, natural
from .contracts import MAX_MINUTE, MAX_PAGE_ROWS, MAX_PAGES, Page, Trace


def read_trace(raw, last_minute):
    data = expect_dict(raw, 'trace')
    identifier = code(data.get('trace'), 'trace')
    depot = code(data.get('depot'), 'depot')
    fault = natural(data.get('fault'), 'fault', 0, last_minute)
    stop = natural(data.get('stop'), 'stop', fault, last_minute)
    outcome = data.get('outcome')
    if outcome not in ('restored', 'censored'):
        raise Invalid('outcome must be restored or censored')
    if stop - fault > MAX_MINUTE:
        raise Invalid('trace exceeds retained minutes')
    return Trace(identifier, depot, fault, stop, outcome)


def trace_data(trace):
    return {'trace': trace.code, 'depot': trace.depot, 'fault': trace.fault, 'stop': trace.stop,
            'outcome': trace.outcome}


def page_data(page):
    return {'worker': page.worker, 'page': page.number, 'rows': [trace_data(row) for row in page.rows]}


def read_page(payload, minute):
    worker = code(payload.get('worker'), 'worker')
    number = natural(payload.get('page'), 'page', 0, MAX_PAGES - 1)
    records = payload.get('rows')
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_PAGE_ROWS:
        raise Invalid('page requires a bounded number of traces')
    rows = tuple(sorted((read_trace(raw, minute) for raw in records), key=lambda row: row.code))
    if len(rows) != len({row.code for row in rows}):
        raise Invalid('duplicate trace in a page')
    return Page(worker, number, rows)


def upload(state, page):
    position = str(page.number)
    body = page_data(page)
    fingerprint = digest(body)
    old = state['pages'].get(position)
    if old is not None:
        if old['digest'] != fingerprint:
            raise Conflict('page number already bound to different traces')
        return {'replayed': True, 'digest': fingerprint, 'traces': len(page.rows)}
    if state['receipt'] is not None:
        raise Conflict('worker intake is closed')
    state['pages'][position] = {'body': body, 'digest': fingerprint}
    return {'replayed': False, 'digest': fingerprint, 'traces': len(page.rows)}


def close(state, count):
    count = natural(count, 'pages', 1, MAX_PAGES)
    closed = state['receipt']
    if closed is not None:
        if closed['pages'] != count:
            raise Conflict('worker receipt already closed with different page count')
        return closed | {'replayed': True}
    wanted = {str(value) for value in range(count)}
    actual = state['pages'].keys()
    if wanted != actual:
        raise Invalid(f'page sequence mismatch, expected {count} contiguous pages from zero')
    signatures = [state['pages'][str(position)]['digest'] for position in range(count)]
    entries = sum(len(r['body']['rows']) for r in state['pages'].values())
    receipt = {'pages': count, 'digest': digest(signatures), 'traces': entries}
    state['receipt'] = receipt
    return receipt | {'replayed': False}


def rows_for(state, minute):
    for position in sorted(state['pages'], key=int):
        loaded = read_page(state['pages'][position]['body'], minute)
        yield from loaded.rows


def batches(workers, minute):
    seen = set()
    for worker, state in sorted(workers.items()):
        if state['receipt'] is None:
            raise Invalid(f'missing receipt for {worker}')
        for trace in rows_for(state, minute):
            if trace.code in seen:
                raise Conflict(f'trace {trace.code} occurs in multiple pages')
            seen.add(trace.code)
            yield trace


def review(state, minute):
    grouped = {}
    completed, truncated = 0, 0
    occupied = []
    for trace in rows_for(state, minute):
        slot = grouped.setdefault(trace.depot, Counter())
        slot[trace.outcome] += 1
        completed += int(trace.restored)
        truncated += int(not trace.restored)
        occupied.append(trace.elapsed)
    return {'pages': len(state['pages']), 'closed': state['receipt'] is not None,
            'restored': completed, 'censored': truncated,
            'per_depot': {name: dict(counts) for name, counts in sorted(grouped.items())},
            'min_elapsed': min(occupied, default=None), 'max_elapsed': max(occupied, default=None)}


def elapsed_profile(state, minute, width):
    width = natural(width, 'bucket width', 1, MAX_MINUTE)
    slots: dict[int, Counter] = {}
    recovered_sum = 0
    for trace in rows_for(state, minute):
        bucket = trace.elapsed // width * width
        counter = slots.setdefault(bucket, Counter())
        counter[trace.outcome] += 1
        if trace.restored:
            recovered_sum += trace.elapsed
    return {'width': width, 'recovered_minutes': recovered_sum,
            'buckets': [{'begin': start, 'past': start + width, 'restored': value['restored'],
                         'censored': value['censored']} for start, value in sorted(slots.items())]}


def clock_span(state, minute, depot):
    traces = [trace for trace in rows_for(state, minute) if depot is None or trace.depot == depot]
    first = min((trace.fault for trace in traces), default=None)
    last = max((trace.stop for trace in traces), default=None)
    return {'depot': depot, 'first_fault': first, 'last_observation': last, 'traces': len(traces),
            'boundary_censors': sum(trace.stop == minute and not trace.restored for trace in traces)}


def verify(state, cutoff, worker):
    fingerprints = []
    seen = set()
    totals = Counter()
    for slot, reservation in sorted(state['pages'].items(), key=lambda item: int(item[0])):
        prepared = read_page(reservation['body'], cutoff)
        if prepared.worker != worker or str(prepared.number) != slot:
            raise Conflict('stored page has mismatched owner or index')
        expected = digest(page_data(prepared))
        if reservation['digest'] != expected:
            raise Conflict('stored page failed checksum')
        fingerprints.append(expected)
        for trace in prepared.rows:
            if trace.code in seen:
                raise Conflict(f'trace {trace.code} repeated across worker pages')
            seen.add(trace.code)
            totals[trace.outcome] += 1
    receipt = state['receipt']
    if receipt is not None:
        if receipt['pages'] != len(fingerprints) or receipt['digest'] != digest(fingerprints):
            raise Conflict('closed worker receipt disagrees with stored pages')
        if receipt['traces'] != len(seen):
            raise Conflict('closed worker receipt has incorrect count')
    return {'worker': worker, 'pages': len(fingerprints), 'traces': len(seen),
            'censored': totals['censored'], 'restored': totals['restored'], 'has_receipt': receipt is not None}


def trace_locations(state, cutoff, wanted):
    owner = []
    for index in sorted(state['pages'], key=int):
        envelope = state['pages'][index]
        page = read_page(envelope['body'], cutoff)
        for trace in page.rows:
            if trace.code == wanted:
                owner.append({'worker': page.worker, 'page': page.number, 'page_digest': envelope['digest'],
                              'row': trace_data(trace), 'elapsed': trace.elapsed})
                break
    return owner
