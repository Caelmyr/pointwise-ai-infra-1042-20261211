from collections import Counter

from ..common import Conflict, Invalid, Missing, code, codes, digest
from ..latency import service as latency
from ..scopes import service as scopes
from ..trial import service as trial
from .contracts import MAX_RELEASE_SCOPES, Reference


def reference(run, scope):
    freeze = trial.frozen(run)
    return Reference(run['trial']['run'], freeze['freeze'], scope.code, scopes.revision(scope))


def stamp(ref):
    return {'run': ref.run, 'freeze': ref.freeze, 'scope': ref.scope, 'scope_revision': ref.revision}


def prepare(run, scope):
    ref = reference(run, scope)
    observations = scopes.members(scope, trial.selected_source(run))
    curve = latency.assemble(observations)
    body = {'ref': stamp(ref), 'curve': latency.data(curve), 'membership': [trace.code for trace in observations],
            'deadline': scope.deadline, 'deadline_recovery': scopes.pair(latency.recovery_at(curve, scope.deadline)),
            'floor': scopes.pair(scope.floor), 'minimum': scope.minimum}
    return body | {'digest': digest(body)}


def current_preview(run, name):
    scope = trial.scope_by_name(run, name)
    ref = reference(run, scope)
    preview = run['previews'].get(scope.code)
    if preview is None:
        raise Missing('scope has not been previewed')
    if preview['ref'] != stamp(ref):
        raise Conflict('preview belongs to a superseded scope or freeze')
    return preview


def save_preview(run, name):
    scope = trial.scope_by_name(run, name)
    preview = prepare(run, scope)
    prior = run['previews'].get(name)
    run['previews'][name] = preview
    return preview | {'replayed': prior == preview}


def public_body(preview):
    return {name: value for name, value in preview.items() if name not in {'membership', 'digest'}}


def release_batch(run, requested):
    names = codes(requested, 'scope', MAX_RELEASE_SCOPES)
    previews = [current_preview(run, name) for name in names]
    envelopes = []
    for name, preview in zip(names, previews):
        if preview['curve']['size'] < preview['minimum']:
            raise Invalid(f'scope {name} failed minimum publication size')
        body = public_body(preview)
        fingerprint = digest(body)
        current = run['published'].get(name)
        if current is not None and current['bulletin'] != fingerprint:
            raise Conflict('published bulletin has a different payload')
        reservation = body | {'bulletin': fingerprint}
        envelopes.append((name, reservation, current is not None))
    for name, body, replayed in envelopes:
        if not replayed:
            run['published'][name] = body
    return {'published': [body | {'replayed': replayed} for _, body, replayed in envelopes]}


def view(run, name):
    name = code(name, 'scope')
    released = run['published'].get(name)
    if released is None:
        raise Missing('scope has no published bulletin')
    return released


def summary(run, last_scope=None, limit=25):
    names = sorted(run['published'])
    page = [name for name in names if last_scope is None or name > last_scope]
    values = []
    for scope in page[:limit]:
        bulletin = run['published'][scope]
        values.append({'scope': scope, 'bulletin': bulletin['bulletin'], 'size': bulletin['curve']['size'],
                       'deadline': bulletin['deadline'], 'deadline_recovery': bulletin['deadline_recovery']})
    return {'bulletins': values, 'next_scope': page[limit - 1] if len(page) > limit else None}


def review(run):
    stages = Counter()
    entries = []
    for name in sorted(run['scopes']):
        preview = run['previews'].get(name)
        bulletin = run['published'].get(name)
        state = 'awaiting-preview' if preview is None else 'private-preview'
        if bulletin is not None:
            state = 'published'
        elif preview is not None and preview['curve']['size'] < preview['minimum']:
            state = 'below-minimum'
        stages[state] += 1
        entries.append({'scope': name, 'state': state, 'bulletin': None if bulletin is None else bulletin['bulletin'],
                        'size': None if preview is None else preview['curve']['size']})
    return {'counts': dict(stages), 'scopes': entries}


def public_window(run, name, start, end):
    bulletin = view(run, name)
    curve = latency.restore(bulletin['curve'])
    counts = latency.span(curve, start, end)
    return {'ref': bulletin['ref'], 'bulletin': bulletin['bulletin'], 'counts': counts}


def verify_publication(run, name, expected=None):
    released = view(run, name)
    scope = trial.scope_by_name(run, name)
    ref = stamp(reference(run, scope))
    if released['ref'] != ref:
        raise Conflict('bulletin lineage failed verification')
    content = {key: value for key, value in released.items() if key != 'bulletin'}
    observed = digest(content)
    if released['bulletin'] != observed or (expected is not None and observed != expected):
        raise Conflict('bulletin fingerprint failed verification')
    curve = latency.restore(released['curve'])
    measured = latency.recovery_at(curve, scope.deadline)
    if measured != scopes.ratio(released['deadline_recovery']):
        raise Invalid('published recovery is inconsistent with curve')
    return {'ref': ref, 'bulletin': observed, 'verified': True, 'observations': curve.size,
            'eligible': measured >= scope.floor}


def bundle(run, raw):
    requested = codes(raw, 'scope', MAX_RELEASE_SCOPES)
    seal = trial.frozen(run)
    packets = []
    for scope in sorted(requested):
        valid = verify_publication(run, scope)
        item = view(run, scope)
        packets.append({'scope': scope, 'bulletin': valid['bulletin'], 'size': valid['observations'],
                        'deadline': item['deadline'], 'recovery': item['deadline_recovery']})
    manifest = {'run': seal['run'], 'freeze': seal['freeze'], 'entries': packets}
    return manifest | {'bundle': digest(manifest)}


def check_bundle(run, raw):
    if not isinstance(raw, dict) or not isinstance(raw.get('entries'), list):
        raise Invalid('invalid bulletin manifest')
    supplied = raw['entries']
    if any(not isinstance(entry, dict) for entry in supplied):
        raise Invalid('invalid bulletin manifest entry')
    regenerated = bundle(run, [entry.get('scope') for entry in supplied])
    if regenerated != raw:
        raise Conflict('manifest failed verification against published bulletins')
    return {'bundle': regenerated['bundle'], 'verified': True, 'entries': len(supplied)}


def release_matrix(run):
    seal = trial.frozen(run)
    matrix = []
    for scope_name, bulletin in sorted(run['published'].items()):
        verification = verify_publication(run, scope_name)
        assigned = [permit for permit in run['permits'].values() if permit['bulletin'] == bulletin['bulletin']]
        state = Counter(permit['status'] for permit in assigned)
        matrix.append({'scope': scope_name, 'bulletin': verification['bulletin'],
                       'samples': verification['observations'], 'eligible': verification['eligible'],
                       'ready': state['ready'], 'closed': state['closed']})
    return {'run': seal['run'], 'freeze': seal['freeze'], 'lineage': matrix}
