from ..bulletins import service as bulletin
from ..clearance import service as clearance
from ..common import Invalid, Missing, code, expect_dict, natural
from ..latency import service as latency
from ..reports import service as reports
from ..scopes import service as scopes
from ..survival import service as survival
from ..traces import service as traces
from ..traces.contracts import MAX_MINUTE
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


# --- Version 2 product-limit report contract -------------------------------

def report_preview(registry, body):
    return reports.save_preview(run_for(registry, body), body.get('scope'))


def report_assess(registry, body):
    run = run_for(registry, body)
    preview = reports.current_preview(run, body.get('scope'))
    curve = survival.restore(preview['curve'])
    report = {'scope': body.get('scope'), 'curve': preview['curve'],
              'size': curve.size,
              'deadline': preview['deadline'],
              'deadline_recovery': preview['deadline_recovery'],
              'floor': preview['floor'], 'minimum': preview['minimum']}
    if 'at' in body:
        minute = natural(body['at'], 'relative minute', 0, MAX_MINUTE)
        report['at'] = {'minute': minute,
                        'recovery': scopes.pair(survival.recovery_at(curve, minute)),
                        'survival': scopes.pair(survival.survival_at(curve, minute))}
    return report


def report_publish(registry, body):
    permits = body.get('permits')
    return reports.release_plan(run_for(registry, body), body.get('scopes'), permits)


def report_view(registry, body):
    return reports.view(run_for(registry, body), body.get('scope'))


def report_releases(registry, body):
    run = run_for(registry, body)
    limit = natural(body.get('limit', 25), 'page limit', 1, 100)
    start = None if 'after_scope' not in body else code(body['after_scope'], 'scope cursor')
    return reports.summary(run, start, limit)


def report_review(registry, body):
    return reports.review(run_for(registry, body))


def report_verify(registry, body):
    return reports.verify_publication(run_for(registry, body), body.get('scope'), body.get('bulletin'))


def report_gate(registry, body):
    run = run_for(registry, body)
    return reports.check(run, reports.read_intents([body])[0])


def report_issue(registry, body):
    run = run_for(registry, body)
    return reports.issue_permit(run, reports.read_intents([body])[0])


def report_permit_view(registry, body):
    return reports.view_permit(run_for(registry, body), body.get('ticket'))


def report_permit_close(registry, body):
    return reports.complete(run_for(registry, body), body)


def report_permits(registry, body):
    status = body.get('status', 'any')
    if status not in ('ready', 'closed', 'any'):
        raise Invalid('unknown clearance status')
    purpose = body.get('purpose')
    last = body.get('last_ticket')
    limit = natural(body.get('limit', 25), 'page limit', 1, 100)
    return reports.permits_window(run_for(registry, body), status, purpose,
                                  None if last is None else code(last, 'ticket cursor'), limit)


def report_permit_verify(registry, body):
    return reports.verify_ticket(run_for(registry, body), body.get('ticket'))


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

    # Version 2 product-limit report contract.
    Tool('report-preview', 'POST', 'Compute and retain a v2 product-limit report preview', report_preview),
    Tool('report-view', 'GET', 'Read a published v2 external report', report_view),
    Tool('report-releases', 'GET', 'List published v2 reports without membership', report_releases),
    Tool('report-review', 'GET', 'Review staff v2 preview and publication state', report_review),
    Tool('report-verify', 'GET', 'Verify v2 report fingerprint and risk table', report_verify),
    Tool('report-publish', 'POST', 'Publish v2 reports under membership-difference protection', report_publish),
    Tool('report-gate-check', 'GET', 'Preview a v2 permit decision', report_gate),
    Tool('report-permit', 'POST', 'Issue a v2 readiness permit', report_issue),
    Tool('report-permit-view', 'GET', 'Read a v2 readiness permit', report_permit_view),
    Tool('report-permit-close', 'POST', 'Record a completed or withdrawn v2 permit', report_permit_close),
    Tool('report-permits', 'GET', 'Browse v2 permits', report_permits),
    Tool('report-permit-verify', 'GET', 'Verify v2 permit evidence lineage', report_permit_verify),
    Tool('report-assess', 'GET', 'Inspect a retained v2 report risk table', report_assess),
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
