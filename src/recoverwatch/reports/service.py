"""Version 2 recovery reports with set-difference publication protection.

A report uses the frozen trial and a registered scope, computes a
product-limit recovery curve over the scope's actual trace membership, and
keeps the raw membership private inside staff previews. Publication is
guarded against the single-trace difference attack: under one freeze, the
recipient may never hold two external reports whose actual member sets are in
strict containment with a difference of exactly one trace. Scope names,
fleet configuration and member counts never substitute for the real frozen
member sets.
"""

import re

from ..common import Conflict, Invalid, Missing, code, codes, digest
from ..scopes import service as scopes
from ..scopes.contracts import PURPOSES
from ..survival import service as survival
from ..trial import service as trial
from .contracts import MAX_PLAN_PERMITS, MAX_PLAN_SCOPES, ReportIntent


def _store(run):
    """Lazily add v2 storage so books written by the old registry stay readable."""

    run.setdefault('report_previews', {})
    run.setdefault('report_published', {})
    run.setdefault('report_permits', {})
    return run


# ---------------------------------------------------------------------------
# Report construction and private previews
# ---------------------------------------------------------------------------

def _reference(run, scope):
    seal = trial.frozen(run)
    return {'run': run['trial']['run'], 'freeze': seal['freeze'], 'scope': scope.code,
            'scope_revision': scopes.revision(scope), 'contract': 2}


def prepare(run, scope):
    ref = _reference(run, scope)
    observations = scopes.members(scope, trial.selected_source(run))
    curve = survival.assemble(observations)
    body = {'ref': ref, 'curve': survival.data(curve),
            'membership': sorted(trace.code for trace in observations),
            'deadline': scope.deadline,
            'deadline_recovery': scopes.pair(survival.recovery_at(curve, scope.deadline)),
            'floor': scopes.pair(scope.floor), 'minimum': scope.minimum}
    return body | {'digest': digest(body)}


def current_preview(run, name):
    _store(run)
    scope = trial.scope_by_name(run, name)
    preview = run['report_previews'].get(scope.code)
    if preview is None:
        raise Missing('scope has no v2 report preview')
    if preview['ref'] != _reference(run, scope):
        raise Conflict('report preview belongs to a superseded scope or freeze')
    return preview


def save_preview(run, name):
    _store(run)
    scope = trial.scope_by_name(run, name)
    trial.frozen(run)
    preview = prepare(run, scope)
    prior = run['report_previews'].get(name)
    run['report_previews'][name] = preview
    return preview | {'replayed': prior == preview}


def public_body(preview):
    """The external report exposes aggregates only; membership never leaves."""

    return {key: value for key, value in preview.items() if key not in {'membership', 'digest'}}


# ---------------------------------------------------------------------------
# Membership protection: the single-trace difference attack
# ---------------------------------------------------------------------------

def forbidden_pair(left, right):
    """Strict containment with a difference set of exactly one trace."""

    if left == right or not left or not right:
        return False
    if left < right:
        smaller, larger = left, right
    elif right < left:
        smaller, larger = right, left
    else:
        return False
    return len(larger) - len(smaller) == 1


def member_set(run, name):
    scope = trial.scope_by_name(run, name)
    return frozenset(trace.code for trace in scopes.members(scope, trial.selected_source(run)))


# ---------------------------------------------------------------------------
# Protected publication plans
# ---------------------------------------------------------------------------

def read_intents(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PLAN_PERMITS:
        raise Invalid('report permits require a nonempty bounded list')
    intents = []
    for item in raw:
        if not isinstance(item, dict):
            raise Invalid('permit request must be an object')
        name = code(item.get('scope'), 'scope')
        purpose = item.get('purpose')
        if purpose not in PURPOSES:
            raise Invalid('unknown clearance purpose')
        ticket = code(item.get('ticket'), 'ticket')
        supervisor = code(item.get('supervisor'), 'supervisor')
        proof = item.get('bulletin')
        if proof is not None and (not isinstance(proof, str) or re.fullmatch(r'[0-9a-f]{64}', proof) is None):
            raise Invalid('invalid bulletin reference')
        intents.append(ReportIntent(name, purpose, ticket, supervisor, proof))
    if len({intent.ticket for intent in intents}) != len(intents):
        raise Invalid('duplicate permit ticket in publication plan')
    return intents


def release_plan(run, requested_scopes, raw_permits=None):
    _store(run)
    names = codes(requested_scopes, 'scope', MAX_PLAN_SCOPES)
    intents = read_intents(raw_permits) if raw_permits else []
    if any(intent.scope not in names for intent in intents):
        raise Invalid('permit requests must target a scope carried by this publication plan')
    previews = {name: current_preview(run, name) for name in names}

    # All minimum-size validation happens before any write.
    for name in names:
        if previews[name]['curve']['size'] < previews[name]['minimum']:
            raise Invalid(f'scope {name} failed minimum publication size')

    sets = {name: member_set(run, name) for name in names}
    published_names = set(run['report_published'])
    history = {name: member_set(run, name) for name in published_names}

    # Deterministic production policy, independent of request ordering or any
    # caller switch: evaluate candidates by actual frozen set size, then name.
    candidates = sorted(names, key=lambda name: (len(sets[name]), name))
    accepted, withheld = [], []
    for name in candidates:
        blocker, blocker_set = None, None
        for other in accepted:
            if forbidden_pair(sets[name], sets[other]):
                blocker, blocker_set = other, sets[other]
                break
        if blocker is None:
            for other, other_set in sorted(history.items()):
                if forbidden_pair(sets[name], other_set):
                    blocker, blocker_set = other, other_set
                    break
        if blocker is None:
            accepted.append(name)
        else:
            smaller, larger = sorted((sets[name], blocker_set), key=lambda item: (len(item),))
            withheld.append({'scope': name, 'reason': 'single-trace membership difference blocked',
                             'conflicts_with': blocker,
                             'difference_size': len(larger) - len(smaller)})

    published, replayed_scopes = [], []
    for name in accepted:
        body = public_body(previews[name])
        fingerprint = digest(body)
        existing = run['report_published'].get(name)
        if existing is not None:
            if existing['bulletin'] != fingerprint:
                raise Conflict('published v2 report has a different payload')
            replayed_scopes.append(name)
        else:
            run['report_published'][name] = body | {'bulletin': fingerprint}
        published.append({'scope': name} | run['report_published'][name]
                         | {'replayed': name in replayed_scopes})

    permits, denied = [], []
    for intent in intents:
        if intent.scope not in accepted:
            denied.append({'ticket': intent.ticket, 'scope': intent.scope,
                           'reason': 'scope report withheld by membership protection'})
            continue
        try:
            permits.append(issue_permit(run, intent))
        except Invalid as exc:
            # A correct but floor-failing report still publishes; only the
            # business action is refused. The whole plan stays committed.
            denied.append({'ticket': intent.ticket, 'scope': intent.scope, 'reason': str(exc)})

    return {'published': published,
            'withheld': withheld,
            'permits': permits,
            'denied_permits': denied}


# ---------------------------------------------------------------------------
# Public and staff reads
# ---------------------------------------------------------------------------

def view(run, name):
    _store(run)
    name = code(name, 'scope')
    released = run['report_published'].get(name)
    if released is None:
        raise Missing('scope has no published v2 report')
    return released


def summary(run, last_scope=None, limit=25):
    _store(run)
    names = sorted(run['report_published'])
    page = [name for name in names if last_scope is None or name > last_scope]
    entries = []
    for name in page[:limit]:
        bulletin = run['report_published'][name]
        entries.append({'scope': name, 'bulletin': bulletin['bulletin'],
                        'size': bulletin['curve']['size'], 'contract': 2,
                        'deadline': bulletin['deadline'],
                        'deadline_recovery': bulletin['deadline_recovery']})
    return {'reports': entries, 'next_scope': page[limit - 1] if len(page) > limit else None}


def review(run):
    _store(run)
    entries = []
    for name in sorted(run['scopes']):
        preview = run['report_previews'].get(name)
        bulletin = run['report_published'].get(name)
        state = 'awaiting-preview' if preview is None else 'private-preview'
        if bulletin is not None:
            state = 'published'
        elif preview is not None and preview['curve']['size'] < preview['minimum']:
            state = 'below-minimum'
        entries.append({'scope': name, 'contract': 2, 'state': state,
                        'bulletin': None if bulletin is None else bulletin['bulletin'],
                        'size': None if preview is None else preview['curve']['size']})
    return {'scopes': entries}


def verify_publication(run, name, expected=None):
    released = view(run, name)
    scope = trial.scope_by_name(run, name)
    ref = _reference(run, scope)
    if released['ref'] != ref:
        raise Conflict('v2 report lineage failed verification')
    content = {key: value for key, value in released.items() if key != 'bulletin'}
    observed = digest(content)
    if released['bulletin'] != observed or (expected is not None and observed != expected):
        raise Conflict('v2 report fingerprint failed verification')
    curve = survival.restore(released['curve'])
    measured = survival.recovery_at(curve, scope.deadline)
    if measured != scopes.ratio(released['deadline_recovery']):
        raise Invalid('published v2 recovery is inconsistent with risk table')
    return {'ref': ref, 'bulletin': observed, 'verified': True, 'observations': curve.size,
            'eligible': measured >= scope.floor}


# ---------------------------------------------------------------------------
# Permits against published v2 reports
# ---------------------------------------------------------------------------

def check(run, intent):
    scope = trial.scope_by_name(run, intent.scope)
    if scope.purpose != intent.purpose:
        raise Invalid('scope cannot be used for requested clearance purpose')
    report = view(run, scope.code)
    seal = trial.frozen(run)
    if report['ref']['freeze'] != seal['freeze'] or report['ref']['scope_revision'] != scopes.revision(scope):
        raise Conflict('v2 report belongs to a different trial release')
    if intent.bulletin is not None and intent.bulletin != report['bulletin']:
        raise Conflict('requested bulletin differs from the published v2 report')
    recovery = scopes.ratio(report['deadline_recovery'])
    if recovery < scope.floor:
        raise Invalid('published v2 recovery misses the clearance floor')
    return {'run': seal['run'], 'freeze': seal['freeze'], 'scope': scope.code, 'ticket': intent.ticket,
            'purpose': scope.purpose, 'bulletin': report['bulletin'], 'supervisor': intent.supervisor,
            'contract': 2, 'deadline': scope.deadline,
            'observed_recovery': scopes.pair(recovery), 'required_recovery': scopes.pair(scope.floor)}


def issue_permit(run, intent):
    _store(run)
    authorization = check(run, intent)
    tag = digest(authorization)
    prior = run['report_permits'].get(intent.ticket)
    if prior is not None:
        if prior['permit'] != tag:
            raise Conflict('ticket already issued against a different authorization')
        return prior | {'replayed': True}
    record = authorization | {'permit': tag, 'status': 'ready', 'completion': None}
    run['report_permits'][intent.ticket] = record
    return record | {'replayed': False}


def view_permit(run, ticket):
    _store(run)
    name = code(ticket, 'ticket')
    stored = run['report_permits'].get(name)
    if stored is None:
        raise Missing('unknown v2 clearance ticket')
    return stored


def complete(run, request):
    _store(run)
    record = view_permit(run, request.get('ticket'))
    supervisor = code(request.get('supervisor'), 'supervisor')
    if supervisor != record['supervisor']:
        raise Conflict('permit is assigned to a different supervisor')
    outcome = request.get('outcome')
    if outcome not in ('performed', 'withdrawn'):
        raise Invalid('unknown completion outcome')
    note = request.get('note', '')
    if not isinstance(note, str) or len(note) > 200:
        raise Invalid('invalid completion note')
    if outcome == 'withdrawn' and not note.strip():
        raise Invalid('withdrawal requires a note')
    result = {'outcome': outcome, 'note': note.strip()}
    if record['completion'] is not None:
        if result != record['completion']:
            raise Conflict('already completed with different outcome')
        return record | {'replayed': True}
    record['completion'] = result
    record['status'] = 'closed'
    return record | {'replayed': False}


def permits_window(run, status='any', purpose=None, last_ticket=None, limit=25):
    _store(run)
    records = []
    for name, record in sorted(run['report_permits'].items()):
        if last_ticket is not None and name <= last_ticket:
            continue
        if status != 'any' and status != record['status']:
            continue
        if purpose is not None and record['purpose'] != purpose:
            continue
        records.append(record)
        if len(records) > limit:
            break
    return {'permits': records[:limit],
            'next_ticket': records[limit - 1]['ticket'] if len(records) > limit else None}


def verify_ticket(run, ticket):
    record = view_permit(run, ticket)
    verified = verify_publication(run, record['scope'], record['bulletin'])
    claims = {key: value for key, value in record.items() if key not in {'permit', 'status', 'completion'}}
    if record['freeze'] != verified['ref']['freeze'] or digest(claims) != record['permit']:
        raise Conflict('v2 permit failed lineage or fingerprint verification')
    return {'ticket': record['ticket'], 'permit': record['permit'], 'bulletin': verified['bulletin'],
            'contract': 2, 'status': record['status'], 'verified': True}
