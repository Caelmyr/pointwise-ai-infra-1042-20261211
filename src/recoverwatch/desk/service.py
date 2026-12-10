from ..bulletins import service as bulletin
from ..clearance import service as clearance
from ..common import Missing, code, expect_dict, natural
from ..latency import service as latency
from ..scopes import service as scopes
from ..traces import service as traces
from ..trial import service as trial
from ..vault import Vault
from .contracts import Tool


def run_for(registry, body):
    return trial.lookup(registry, body.get('run'))


def trial_list(registry, body):
    build = body.get('build')
    return trial.index(registry, None if build is None else code(build, 'build'))


def stage(registry, body):
    return trial.stage(run_for(registry, body), body)


def close_worker(registry, body):
    run = run_for(registry, body)
    worker = trial.worker_state(run, body.get('worker'))
    return traces.close(worker, body.get('pages'))


def worker_profile(registry, body):
    run = run_for(registry, body)
    worker = trial.worker_state(run, body.get('worker'))
    cutoff = run['trial']['cutoff']
    stats = traces.review(worker, cutoff)
    if 'bucket' in body:
        stats['profile'] = traces.elapsed_profile(worker, cutoff, body['bucket'])
    if 'depot' in body:
        stats['clock_span'] = traces.clock_span(worker, cutoff, code(body['depot'], 'depot'))
    return stats


def enroll(registry, body):
    return trial.enroll(run_for(registry, body), body)


def scope_inventory(registry, body):
    run = run_for(registry, body)
    options = [scopes.read(item) for item in run['scopes'].values()]
    if 'purpose' in body:
        return {'scopes': scopes.select_for_purpose(options, body['purpose'])}
    return scopes.enrollment_view(options, run['trial']['depots'])


def scope_review(registry, body):
    run = run_for(registry, body)
    scope = trial.scope_by_name(run, body.get('scope'))
    if 'proposal' in body:
        candidate = scopes.read(body['proposal'])
        scopes.validate_depots(candidate, run['trial']['depots'])
        return scopes.structural_change(scope, candidate)
    trial.frozen(run)
    source = trial.selected_source(run)
    if 'cutoffs' in body:
        return scopes.coverage_over_time(scope, source, body['cutoffs'])
    return scopes.count_for(scope, source) | {'depots': scopes.depot_summary(source, scope)}


def preview(registry, body):
    return bulletin.save_preview(run_for(registry, body), body.get('scope'))


def assess(registry, body):
    current = bulletin.current_preview(run_for(registry, body), body.get('scope'))
    curve = latency.restore(current['curve'])
    report = latency.overview(curve)
    if 'probabilities' in body:
        report['quantiles'] = latency.quantiles(curve, body['probabilities'])
    if 'horizon' in body:
        report['exposure'] = latency.exposure(curve, body['horizon'])
    if 'milestones' in body:
        report['milestones'] = latency.milestone_curve(curve, body['milestones'])
    if 'clock_bins' in body:
        report['bin_counts'] = latency.minute_bins(curve, body['clock_bins'])
    if 'at_least' in body:
        report['first_meeting_floor'] = latency.first_reaching(curve, scopes.ratio(body['at_least']))
    return report


def compare(registry, body):
    run = run_for(registry, body)
    before = bulletin.current_preview(run, body.get('baseline'))
    after = bulletin.current_preview(run, body.get('scope'))
    return latency.compare(latency.restore(before['curve']), latency.restore(after['curve']), body.get('minutes'))


def publish(registry, body):
    return bulletin.release_batch(run_for(registry, body), body.get('scopes'))


def read_bulletin(registry, body):
    run = run_for(registry, body)
    name = body.get('scope')
    return bulletin.view(run, name)


def curve_window(registry, body):
    run = run_for(registry, body)
    return bulletin.public_window(run, body.get('scope'), body.get('start'), body.get('end'))


def releases(registry, body):
    run = run_for(registry, body)
    limit = natural(body.get('limit', 25), 'page limit', 1, 100)
    start = None if 'after_scope' not in body else code(body['after_scope'], 'scope cursor')
    return bulletin.summary(run, start, limit)


def gate_check(registry, body):
    return clearance.check(run_for(registry, body), clearance.intent(body))


def issue(registry, body):
    return clearance.issue(run_for(registry, body), clearance.intent(body))


def close(registry, body):
    return clearance.complete(run_for(registry, body), body)


def list_permits(registry, body):
    return clearance.window(run_for(registry, body), clearance.selection(body))


TOOLS = (
    Tool('trials', 'GET', 'Browse the trial register', trial_list),
    Tool('enroll', 'POST', 'Open an inference trial', trial.register),
    Tool('progress', 'GET', 'Check the trial and worker receipts', lambda book, body: trial.progress(run_for(book, body))),
    Tool('intake', 'POST', 'Stage a page of observations', stage),
    Tool('worker-close', 'POST', 'Seal an intake worker', close_worker),
    Tool('worker-view', 'GET', 'Review local observation quality', worker_profile),
    Tool('readiness', 'GET', 'Check for missing page positions', lambda book, body: trial.readiness(run_for(book, body))),
    Tool('scope-set', 'POST', 'Declare a deployment cohort', enroll),
    Tool('scope-list', 'GET', 'Browse declared cohorts', scope_inventory),
    Tool('scope-review', 'GET', 'Inspect membership counts', scope_review),
    Tool('freeze', 'POST', 'Freeze a fully acknowledged trial', lambda book, body: trial.freeze(run_for(book, body))),
    Tool('preview', 'POST', 'Calculate and retain an internal curve preview', preview),
    Tool('latency-view', 'GET', 'Inspect delay statistics of a preview', assess),
    Tool('compare', 'GET', 'Compare recovery curves at chosen minutes', compare),
    Tool('publish', 'POST', 'Publish a reviewed set of scope bulletins', publish),
    Tool('release-view', 'GET', 'Read a bulletin', read_bulletin),
    Tool('release-window', 'GET', 'Read observation counts for a published time window', curve_window),
    Tool('releases', 'GET', 'List published bulletins', releases),
    Tool('release-review', 'GET', 'Review preview and publication status', lambda book, body: bulletin.review(run_for(book, body))),
    Tool('release-matrix', 'GET', 'Inspect bulletin adoption by clearance teams', lambda book, body: bulletin.release_matrix(run_for(book, body))),
    Tool('gate-check', 'GET', 'Preview a clearance decision', gate_check),
    Tool('permit', 'POST', 'Issue a readiness permit', issue),
    Tool('permit-view', 'GET', 'Read a readiness permit', lambda book, body: clearance.view(run_for(book, body), body.get('ticket'))),
    Tool('permit-close', 'POST', 'Record a completed or withdrawn permit', close),
    Tool('permits', 'GET', 'Browse permits', list_permits),

    Tool('trace-locate', 'GET', 'Trace an observation back to staging receipts', lambda book, body: trial.locate_trace(run_for(book, body), body.get('trace'))),
    Tool('intake-audit', 'GET', 'Verify receipts and frozen data lineage', lambda book, body: trial.audit(run_for(book, body))),
    Tool('cohort-dashboard', 'GET', 'Read cross-depot cohort readiness', lambda book, body: trial.dashboards(run_for(book, body))),
    Tool('release-verify', 'GET', 'Verify bulletin provenance and content', lambda book, body: bulletin.verify_publication(run_for(book, body), body.get('scope'), body.get('bulletin'))),
    Tool('release-bundle', 'GET', 'Build a manifest of published bulletins', lambda book, body: bulletin.bundle(run_for(book, body), body.get('scopes'))),
    Tool('bundle-verify', 'GET', 'Verify a release manifest against public data', lambda book, body: bulletin.check_bundle(run_for(book, body), body.get('manifest'))),
    Tool('scope-queue', 'GET', 'Read readiness and completion by scope', lambda book, body: clearance.compare_scope_queue(run_for(book, body), body.get('scope'))),
    Tool('permit-verify', 'GET', 'Verify clearance evidence lineage', lambda book, body: clearance.verify_ticket(run_for(book, body), body.get('ticket'))),
    Tool('worklist', 'GET', 'Inspect supervisor workload', lambda book, body: clearance.supervisor_worklist(run_for(book, body), body.get('supervisor'))),
)


class Desk:
    def __init__(self, path):
        self.vault = Vault(path)
        self.tools = {tool.name: tool for tool in TOOLS}

    def run(self, action, raw=None):
        if action == 'routes':
            return {'routes': [tool.metadata() for tool in TOOLS]}
        if action == 'healthz':
            with self.vault.transaction():
                return {'status': 'ok'}
        tool = self.tools.get(action)
        if tool is None:
            raise Missing('unknown workbench operation')
        body = {} if raw is None else expect_dict(raw, 'arguments')
        with self.vault.transaction(write=tool.method == 'POST') as book:
            return tool.run(book, body)
