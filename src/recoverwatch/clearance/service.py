from collections import Counter
import re

from ..bulletins import service as bulletins
from ..common import Conflict, Invalid, Missing, code, digest, natural
from ..scopes import service as scopes
from ..scopes.contracts import PURPOSES
from ..trial import service as trial
from .contracts import Intent, MAX_NOTE, Selection


def intent(body):
    name = code(body.get('ticket'), 'ticket')
    supervisor = code(body.get('supervisor'), 'supervisor')
    scope = code(body.get('scope'), 'scope')
    purpose = body.get('purpose')
    if purpose not in PURPOSES:
        raise Invalid('unknown clearance purpose')
    proof = body.get('bulletin')
    if proof is not None and (not isinstance(proof, str) or re.fullmatch(r'[0-9a-f]{64}', proof) is None):
        raise Invalid('invalid bulletin reference')
    return Intent(name, scope, purpose, proof, supervisor)


def check(run, application):
    scope = trial.scope_by_name(run, application.scope)
    if scope.purpose != application.purpose:
        raise Invalid('scope cannot be used for requested clearance purpose')
    bulletin = bulletins.view(run, scope.code)
    seal = trial.frozen(run)
    if bulletin['ref']['freeze'] != seal['freeze'] or bulletin['ref']['scope_revision'] != scopes.revision(scope):
        raise Conflict('bulletin belongs to a different trial release')
    if application.bulletin is not None and application.bulletin != bulletin['bulletin']:
        raise Conflict('requested bulletin differs from published bulletin')
    recovery = scopes.ratio(bulletin['deadline_recovery'])
    if recovery < scope.floor:
        raise Invalid('published recovery misses the clearance floor')
    return {'run': seal['run'], 'freeze': seal['freeze'], 'scope': scope.code, 'ticket': application.ticket,
            'purpose': scope.purpose, 'bulletin': bulletin['bulletin'], 'supervisor': application.supervisor,
            'deadline': scope.deadline, 'observed_recovery': scopes.pair(recovery),
            'required_recovery': scopes.pair(scope.floor)}


def issue(run, application):
    authorization = check(run, application)
    tag = digest(authorization)
    prior = run['permits'].get(application.ticket)
    if prior is not None:
        if prior['permit'] != tag:
            raise Conflict('ticket already issued against a different authorization')
        return prior | {'replayed': True}
    outcome = authorization | {'permit': tag, 'status': 'ready', 'completion': None}
    run['permits'][application.ticket] = outcome
    return outcome | {'replayed': False}


def view(run, ticket):
    name = code(ticket, 'ticket')
    stored = run['permits'].get(name)
    if stored is None:
        raise Missing('unknown clearance ticket')
    return stored


def complete(run, request):
    record = view(run, request.get('ticket'))
    supervisor = code(request.get('supervisor'), 'supervisor')
    if supervisor != record['supervisor']:
        raise Conflict('permit is assigned to a different supervisor')
    outcome = request.get('outcome')
    if outcome not in ('performed', 'withdrawn'):
        raise Invalid('unknown completion outcome')
    note = request.get('note', '')
    if not isinstance(note, str) or len(note) > MAX_NOTE:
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


def selection(body):
    status = body.get('status', 'any')
    if status not in ('ready', 'closed', 'any'):
        raise Invalid('unknown clearance status')
    purpose = body.get('purpose')
    if purpose is not None and purpose not in PURPOSES:
        raise Invalid('unknown clearance purpose')
    ticket = body.get('last_ticket')
    if ticket is not None:
        ticket = code(ticket, 'ticket cursor')
    return Selection(status, ticket, natural(body.get('limit', 25), 'page limit', 1, 100), purpose)


def window(run, filters):
    records = []
    for name, record in sorted(run['permits'].items()):
        if filters.last_ticket is not None and name <= filters.last_ticket:
            continue
        if filters.status != 'any' and filters.status != record['status']:
            continue
        if filters.purpose is not None and record['purpose'] != filters.purpose:
            continue
        records.append(record)
        if len(records) > filters.limit:
            break
    return {'permits': records[:filters.limit],
            'next_ticket': records[filters.limit - 1]['ticket'] if len(records) > filters.limit else None}


def supervisor_worklist(run, supervisor):
    name = code(supervisor, 'supervisor')
    work = [record for record in run['permits'].values() if record['supervisor'] == name]
    counts = Counter(record['purpose'] for record in work if record['status'] == 'ready')
    result = {purpose: counts[purpose] for purpose in PURPOSES}
    return {'supervisor': name, 'planned': result, 'finished': sum(record['status'] == 'closed' for record in work),
            'tickets': sorted(record['ticket'] for record in work if record['status'] == 'ready')}


def compare_scope_queue(run, raw):
    label = code(raw, 'scope')
    scope = trial.scope_by_name(run, label)
    registered = []
    confirmed = slipped = 0
    assignments = Counter()
    for ticket, record in sorted(run['permits'].items()):
        if record['scope'] != label:
            continue
        observed = scopes.ratio(record['observed_recovery'])
        required = scopes.ratio(record['required_recovery'])
        margin = observed - required
        if record['completion'] is None:
            assignments[record['supervisor']] += 1
        elif record['completion']['outcome'] == 'performed':
            confirmed += 1
        else:
            slipped += 1
        registered.append({'ticket': ticket, 'status': record['status'], 'margin': scopes.pair(margin),
                           'supervisor': record['supervisor'], 'permit': record['permit']})
    return {'scope': label, 'purpose': scope.purpose, 'open_by_supervisor': dict(assignments),
            'performed': confirmed, 'withdrawn': slipped, 'queue': registered}


def verify_ticket(run, raw):
    record = view(run, raw)
    verified = bulletins.verify_publication(run, record['scope'], record['bulletin'])
    claims = {key: value for key, value in record.items() if key not in {'permit', 'status', 'completion'}}
    if record['freeze'] != verified['ref']['freeze'] or digest(claims) != record['permit']:
        raise Conflict('permit failed lineage or fingerprint verification')
    return {'ticket': record['ticket'], 'permit': record['permit'], 'bulletin': verified['bulletin'],
            'status': record['status'], 'verified': True}
