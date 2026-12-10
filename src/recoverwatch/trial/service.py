from ..common import Conflict, Invalid, Missing, code, codes, digest, natural
from ..scopes import service as scopes
from ..traces import service as traces
from .contracts import MAX_OBSERVATIONS, MAX_SCOPES, MAX_WORKERS, Trial


def declaration(request):
    return Trial(code(request.get('run'), 'run'), code(request.get('build'), 'build'),
                 tuple(sorted(codes(request.get('depots'), 'depot'))),
                 tuple(sorted(codes(request.get('workers'), 'worker', MAX_WORKERS))),
                 natural(request.get('cutoff'), 'clock cutoff', 0, 10_000_000))


def details(trial):
    return {'run': trial.name, 'build': trial.build, 'depots': list(trial.depots),
            'workers': list(trial.workers), 'cutoff': trial.cutoff}


def register(runs, request):
    trial = declaration(request)
    descriptor = details(trial)
    current = runs.get(trial.name)
    if current is not None:
        if current['trial'] != descriptor:
            raise Conflict('trial already registered under another declaration')
        return descriptor | {'replayed': True}
    runs[trial.name] = {'trial': descriptor, 'scopes': {},
                       'workers': {name: {'pages': {}, 'receipt': None} for name in trial.workers},
                       'freeze': None, 'previews': {}, 'published': {}, 'permits': {},
                       'report_previews': {}, 'report_published': {}, 'report_permits': {}}
    return descriptor | {'replayed': False}


def lookup(runs, raw):
    name = code(raw, 'run')
    if name not in runs:
        raise Missing('unknown trial')
    return runs[name]


def worker_state(run, raw):
    name = code(raw, 'worker')
    record = run['workers'].get(name)
    if record is None:
        raise Missing('worker was not enrolled for this trial')
    return record


def stage(run, request):
    page = traces.read_page(request, run['trial']['cutoff'])
    registered = set(run['trial']['depots'])
    if any(trace.depot not in registered for trace in page.rows):
        raise Invalid('trace depot was not enrolled')
    target = worker_state(run, page.worker)
    return traces.upload(target, page)


def require_open(run):
    if run['freeze'] is not None:
        raise Conflict('trial has been frozen')


def scope_by_name(run, raw):
    label = code(raw, 'scope')
    body = run['scopes'].get(label)
    if body is None:
        raise Missing('scope was not enrolled for this trial')
    return scopes.read(body)


def enroll(run, definition):
    scope = scopes.read(definition)
    scopes.validate_depots(scope, run['trial']['depots'])
    document = scopes.data(scope)
    prior = run['scopes'].get(scope.code)
    if prior == document:
        return document | {'replayed': True, 'revision': scopes.revision(scope)}
    require_open(run)
    if prior is None and len(run['scopes']) >= MAX_SCOPES:
        raise Invalid('trial scope limit reached')
    run['scopes'][scope.code] = document
    return document | {'replayed': False, 'revision': scopes.revision(scope)}


def selected_source(run):
    return list(traces.batches(run['workers'], run['trial']['cutoff']))


def frozen(run):
    result = run['freeze']
    if result is None:
        raise Conflict('trial must be frozen before reviewing curves')
    return result


def freeze(run):
    if run['freeze'] is not None:
        return run['freeze'] | {'replayed': True}
    if not run['scopes']:
        raise Invalid('enroll at least one scope before freezing')
    audit(run)
    rows = selected_source(run)
    if len(rows) > MAX_OBSERVATIONS:
        raise Invalid('trial exceeds retained observation budget')
    signature = {'trial': run['trial'], 'scopes': run['scopes'],
                 'receipts': {name: state['receipt'] for name, state in run['workers'].items()}}
    result = {'run': run['trial']['run'], 'freeze': digest(signature), 'rows': len(rows),
              'workers': sorted(run['workers']), 'scopes': sorted(run['scopes'])}
    run['freeze'] = result
    return result | {'replayed': False}


def progress(run):
    workers = []
    for name, state in sorted(run['workers'].items()):
        workers.append({'worker': name, 'pages': sorted(map(int, state['pages'])),
                        'receipt': state['receipt'], 'ready': state['receipt'] is not None})
    freeze_state = run['freeze']
    return run['trial'] | {'workers': workers, 'frozen': freeze_state is not None,
                           'enrolled_scopes': len(run['scopes']),
                           'freeze': None if freeze_state is None else freeze_state['freeze']}


def index(runs, build):
    items = []
    for name in sorted(runs):
        owner = runs[name]
        if build is not None and owner['trial']['build'] != build:
            continue
        seal = owner['freeze']
        items.append({'run': name, 'build': owner['trial']['build'], 'frozen': seal is not None,
                      'scopes': len(owner['scopes']), 'bulletins': len(owner['published']),
                      'permits': len(owner['permits']), 'observations': None if seal is None else seal['rows']})
    return {'trials': items}


def readiness(run):
    by_worker = []
    pending = 0
    seen = 0
    for name, state in sorted(run['workers'].items()):
        pages = state['pages']
        total = sum(len(item['body']['rows']) for item in pages.values())
        seen += total
        if state['receipt'] is None:
            pending += 1
        page_indices = sorted(map(int, pages))
        absent = sorted(set(range(page_indices[-1] + 1)) - set(page_indices)) if page_indices else []
        by_worker.append({'worker': name, 'rows': total, 'missing_page_numbers': absent})
    return {'pending_workers': pending, 'rows_received': seen, 'worker_gaps': by_worker,
            'may_freeze': pending == 0 and bool(run['scopes']) and run['freeze'] is None}


def audit(run):
    organized = []
    cutoff = run['trial']['cutoff']
    for worker, handoff in sorted(run['workers'].items()):
        organized.append(traces.verify(handoff, cutoff, worker))
    receipt = run['freeze']
    actual = sum(row['traces'] for row in organized)
    expected = None
    if receipt is not None:
        layout = {'trial': run['trial'], 'scopes': run['scopes'],
                  'receipts': {name: state['receipt'] for name, state in run['workers'].items()}}
        expected = digest(layout)
        if receipt['freeze'] != expected or actual != receipt['rows']:
            raise Conflict('frozen trial does not agree with intake receipts')
    return {'run': run['trial']['run'], 'worker_audits': organized, 'rows_audited': actual,
            'verified_freeze': expected}


def dashboards(run):
    announcements = [scopes.read(item) for item in run['scopes'].values()]
    trial_rows = selected_source(run)
    result = scopes.roster_report(announcements, trial_rows)
    result['run'] = run['trial']['run']
    result['worker_count'] = len(run['workers'])
    result['published_count'] = len(run['published'])
    result['phase'] = 'frozen' if run['freeze'] is not None else 'collecting'
    return result


def locate_trace(run, target):
    name = code(target, 'trace')
    records = []
    cutoff = run['trial']['cutoff']
    for worker, state in sorted(run['workers'].items()):
        for row in traces.trace_locations(state, cutoff, name):
            record = row | {'worker_receipt': state['receipt']}
            if row['worker'] != worker:
                raise Conflict('stored trace is staged under another worker')
            records.append(record)
    if not records:
        raise Missing('trace not found in staged trial')
    return {'run': run['trial']['run'], 'trace': name, 'occurrences': records,
            'is_unique': len(records) == 1, 'frozen': run['freeze'] is not None}
