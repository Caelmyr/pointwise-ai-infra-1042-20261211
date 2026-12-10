from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from fractions import Fraction
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
import json
import unittest

from recoverwatch.common import Conflict, Invalid, Missing
from recoverwatch.desk.service import Desk
from recoverwatch.httpd import make_server
from recoverwatch.workloads import observation

from helpers import DeskCase


def row(trace, elapsed, restored, depot='depot', onset=10):
    return observation(trace, elapsed, restored, depot=depot, onset=onset)


def scope(scope, depots, purpose, deadline=3, floor=(1, 2), minimum=3):
    return {'scope': scope, 'depots': depots, 'purpose': purpose,
            'deadline': deadline, 'floor': list(floor), 'minimum': minimum}


class ReportCase(DeskCase):
    def open_run(self, run, depots, worker_rows, cutoff=120):
        workers = sorted(worker_rows)
        self.call('enroll', run=run, build='fw-31', workers=workers, depots=depots, cutoff=cutoff)
        for worker, rows_ in worker_rows.items():
            self.call('intake', run=run, worker=worker, page=0, rows=rows_)
            self.call('worker-close', run=run, worker=worker, pages=1)

    def add_scopes(self, run, definitions):
        for definition in definitions:
            self.call('scope-set', run=run, **definition)

    def preview_all(self, run, names):
        return {name: self.call('report-preview', run=run, scope=name) for name in names}


class TestNumericAcceptance(ReportCase):
    """Two workers, different absolute starts; one censor moves from minute 1 to 3."""

    def build(self, run, censor_at):
        # Worker one restores one trace at relative minute 3 and censors one;
        # worker two censors a further trace at minute 6.
        self.open_run(run, ['wh'], {
            'w1': [row('r1', 3, True, 'wh', onset=10),
                   row('r2', censor_at, False, 'wh', onset=22)],
            'w2': [row('r3', 6, False, 'wh', onset=34)],
        })
        self.add_scopes(run, [scope('only', ['wh'], 'canary', deadline=3, floor=(1, 2), minimum=3)])
        self.call('freeze', run=run)

    def publish_with_permit(self, run, ticket):
        plan = self.call('report-publish', run=run, scopes=['only'], permits=[
            {'scope': 'only', 'purpose': 'canary', 'ticket': ticket,
             'supervisor': 'duty', 'bulletin': None}])
        return plan

    def test_censor_before_recovery_keeps_denominator_at_two(self):
        self.build('case-a', 1)
        preview = self.call('report-preview', run='case-a', scope='only')
        table = [(r['minute'], r['at_risk'], r['recovered'], r['censored'], r['recovery'])
                 for r in preview['curve']['rows']]
        self.assertEqual(table, [(1, 3, 0, 1, [0, 1]), (3, 2, 1, 0, [1, 2]), (6, 1, 0, 1, [1, 2])])
        self.assertEqual(preview['deadline_recovery'], [1, 2])
        plan = self.publish_with_permit('case-a', 'pa')
        self.assertEqual(plan['withheld'], [])
        self.assertEqual(len(plan['permits']), 1)
        self.assertEqual(plan['denied_permits'], [])
        permit = self.call('report-permit-view', run='case-a', ticket='pa')
        self.assertEqual(permit['observed_recovery'], [1, 2])
        self.assertTrue(self.call('report-permit-verify', run='case-a', ticket='pa')['verified'])

    def test_simultaneous_censor_drops_score_to_one_third_and_refuses(self):
        self.build('case-b', 3)
        preview = self.call('report-preview', run='case-b', scope='only')
        minute3 = next(r for r in preview['curve']['rows'] if r['minute'] == 3)
        self.assertEqual((minute3['at_risk'], minute3['recovered'], minute3['censored']), (3, 1, 1))
        self.assertEqual(minute3['recovery'], [1, 3])
        self.assertEqual(preview['deadline_recovery'], [1, 3])
        plan = self.publish_with_permit('case-b', 'pb')
        # The correct report still goes out; only the business action is refused.
        self.assertEqual([r['scope'] for r in plan['published']], ['only'])
        self.assertEqual(plan['permits'], [])
        self.assertEqual(plan['denied_permits'][0]['ticket'], 'pb')
        with self.assertRaisesRegex(Missing, 'unknown v2 clearance ticket'):
            self.call('report-permit-view', run='case-b', ticket='pb')
        with self.assertRaisesRegex(Invalid, 'misses the clearance floor'):
            self.call('report-permit', run='case-b', scope='only', purpose='canary',
                      ticket='pb2', supervisor='duty')
        # Gate check reports the same refusal without consuming a ticket.
        with self.assertRaisesRegex(Invalid, 'misses the clearance floor'):
            self.call('report-gate-check', run='case-b', scope='only', purpose='canary',
                      ticket='pb3', supervisor='duty')


class TestMembershipProtection(ReportCase):
    def fleet_run(self, run='fleet'):
        # West traces recover at 2, 3 and censor at 4; Metro adds a censor at 5;
        # Far has three independent traces in a disjoint depot.
        self.open_run(run, ['west', 'metro', 'far'], {
            'w1': [row('west-1', 2, True, 'west', onset=11),
                   row('west-2', 3, True, 'west', onset=12),
                   row('west-3', 4, False, 'west', onset=13)],
            'w2': [row('metro-extra', 5, False, 'metro', onset=14),
                   row('far-1', 2, True, 'far', onset=21),
                   row('far-2', 3, True, 'far', onset=22),
                   row('far-3', 4, False, 'far', onset=23)],
        })
        self.add_scopes(run, [
            scope('west', ['west'], 'canary'),
            scope('metro', ['west', 'metro'], 'replay'),
            scope('far', ['far'], 'commission'),
        ])
        self.call('freeze', run=run)
        self.preview_all(run, ['west', 'metro', 'far'])

    def test_single_plan_publishes_west_and_far_and_withholds_metro(self):
        self.fleet_run()
        # Request order is deliberately adversarial: metro first.
        plan = self.call('report-publish', run='fleet',
                         scopes=['metro', 'far', 'west'],
                         permits=[
                             {'scope': 'west', 'purpose': 'canary', 'ticket': 'tw', 'supervisor': 's'},
                             {'scope': 'metro', 'purpose': 'replay', 'ticket': 'tm', 'supervisor': 's'},
                             {'scope': 'far', 'purpose': 'commission', 'ticket': 'tf', 'supervisor': 's'}])
        self.assertEqual(sorted(r['scope'] for r in plan['published']), ['far', 'west'])
        blocked = plan['withheld']
        self.assertEqual(len(blocked), 1)
        self.assertEqual(blocked[0]['scope'], 'metro')
        self.assertEqual(blocked[0]['conflicts_with'], 'west')
        self.assertEqual(blocked[0]['difference_size'], 1)
        issued = {p['ticket']: p for p in plan['permits']}
        self.assertEqual(set(issued), {'tw', 'tf'})
        self.assertEqual(issued['tw']['purpose'], 'canary')
        self.assertEqual(issued['tf']['purpose'], 'commission')
        self.assertEqual(plan['denied_permits'], [
            {'ticket': 'tm', 'scope': 'metro',
             'reason': 'scope report withheld by membership protection'}])
        # No other scope's credential can stand in for the withheld metro permit.
        with self.assertRaisesRegex(Missing, 'no published v2 report'):
            self.call('report-permit', run='fleet', scope='metro', purpose='replay',
                      ticket='tm2', supervisor='s')

    def test_withheld_report_remains_a_staff_preview(self):
        self.fleet_run()
        self.call('report-publish', run='fleet', scopes=['west', 'metro', 'far'])
        review = self.call('report-review', run='fleet')
        states = {entry['scope']: entry['state'] for entry in review['scopes']}
        self.assertEqual(states, {'west': 'published', 'metro': 'private-preview', 'far': 'published'})
        internal = self.call('report-assess', run='fleet', scope='metro', at=3)
        # Four metro traces are at risk; recovery is 1 - (3/4)(2/3) = 1/2.
        self.assertEqual(internal['at']['recovery'], [1, 2])
        with self.assertRaisesRegex(Missing, 'no published v2 report'):
            self.call('report-view', run='fleet', scope='metro')

    def test_publication_history_blocks_a_second_dispatch_after_restart(self):
        self.fleet_run()
        self.call('report-publish', run='fleet', scopes=['west'])
        self.desk = Desk(self.path)
        plan = self.call('report-publish', run='fleet', scopes=['metro', 'far'])
        self.assertEqual(sorted(r['scope'] for r in plan['published']), ['far'])
        self.assertEqual(plan['withheld'][0]['scope'], 'metro')
        self.assertEqual(plan['withheld'][0]['conflicts_with'], 'west')
        # Replaying the already published scope is safe and idempotent.
        replay = self.call('report-publish', run='fleet', scopes=['west', 'far'])
        self.assertTrue(all(item['replayed'] for item in replay['published']))
        self.assertEqual(replay['withheld'], [])

    def test_recipient_and_clearance_reads_never_reveal_withheld_membership(self):
        self.fleet_run()
        self.call('report-publish', run='fleet', scopes=['west', 'metro', 'far'])
        catalog = self.call('report-releases', run='fleet')['reports']
        self.assertEqual(sorted(item['scope'] for item in catalog), ['far', 'west'])
        for item in catalog:
            self.assertNotIn('membership', item)
        public = self.call('report-view', run='fleet', scope='west')
        self.assertNotIn('membership', public)
        self.assertEqual(public['ref']['contract'], 2)
        with self.assertRaisesRegex(Missing, 'no published v2 report'):
            self.call('report-view', run='fleet', scope='metro')
        with make_server(self.desk, '127.0.0.1', 0, 'recipient') as server:
            thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
            thread.start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'
                routes = {r['name'] for r in json.load(urlopen(base + '/routes'))['routes']}
                self.assertIn('report-view', routes)
                self.assertNotIn('report-preview', routes)
                self.assertNotIn('report-permit', routes)
                with self.assertRaises(HTTPError) as error:
                    urlopen(base + '/ops/report-view?' + urlencode(
                        {'args': json.dumps({'run': 'fleet', 'scope': 'metro'})}))
                self.assertEqual(error.exception.code, 404)
                seen = json.load(urlopen(base + '/ops/report-releases?' + urlencode(
                    {'args': json.dumps({'run': 'fleet'})})))
                self.assertEqual(sorted(r['scope'] for r in seen['reports']), ['far', 'west'])
            finally:
                server.shutdown()
                thread.join()

    def test_second_delivery_after_restart_still_blocks_withheld_report(self):
        self.fleet_run()
        first = self.call('report-publish', run='fleet', scopes=['west', 'far'])
        self.assertEqual(sorted(r['scope'] for r in first['published']), ['far', 'west'])
        self.desk = Desk(self.path)
        # The recipient replays the full bundle; safe scopes are idempotent and
        # the protected scope is withheld again rather than slipping out.
        second = self.call('report-publish', run='fleet', scopes=['west', 'metro', 'far'])
        self.assertTrue(all(item['replayed'] for item in second['published']))
        self.assertEqual([item['scope'] for item in second['withheld']], ['metro'])
        self.assertEqual(
            sorted(item['scope'] for item in self.call('report-releases', run='fleet')['reports']),
            ['far', 'west'])

    def test_membership_judgement_uses_actual_sets_not_names_or_counts(self):
        # Two scopes with the same member count but disjoint traces are fine.
        self.open_run('equal', ['a', 'b'], {
            'w1': [row('a1', 2, True, 'a'), row('a2', 3, True, 'a'), row('a3', 4, False, 'a')],
            'w2': [row('b1', 2, True, 'b'), row('b2', 3, True, 'b'), row('b3', 4, False, 'b')],
        })
        self.add_scopes('equal', [scope('sa', ['a'], 'canary'), scope('sb', ['b'], 'replay')])
        self.call('freeze', run='equal')
        self.preview_all('equal', ['sa', 'sb'])
        plan = self.call('report-publish', run='equal', scopes=['sa', 'sb'])
        self.assertEqual(plan['withheld'], [])
        # Containment with a difference of two traces is also publishable.
        self.open_run('gap', ['x', 'y'], {
            'w1': [row('x1', 2, True, 'x'), row('x2', 3, False, 'x'), row('x3', 5, True, 'x')],
            'w2': [row('y1', 2, True, 'y'), row('y2', 3, False, 'y')],
        })
        self.add_scopes('gap', [
            scope('sx', ['x'], 'canary', minimum=3),
            scope('sxy', ['x', 'y'], 'replay', minimum=3),
        ])
        self.call('freeze', run='gap')
        self.preview_all('gap', ['sx', 'sxy'])
        plan = self.call('report-publish', run='gap', scopes=['sx', 'sxy'])
        self.assertEqual(plan['withheld'], [])

    def test_concurrent_dispatches_share_the_protection_check(self):
        self.fleet_run()

        def dispatch(_):
            separate = Desk(self.path)
            return separate.run('report-publish', {'run': 'fleet', 'scopes': ['west', 'metro']})

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(dispatch, range(4)))
        # Across every committed dispatch, metro must never appear externally.
        for result in outcomes:
            self.assertNotIn('metro', [r['scope'] for r in result['published']])
        self.assertEqual(
            sorted(item['scope'] for item in self.call('report-releases', run='fleet')['reports']),
            ['west'])

    def test_permit_idempotent_replay_and_readback(self):
        self.fleet_run()
        plan = self.call('report-publish', run='fleet', scopes=['west', 'metro', 'far'], permits=[
            {'scope': 'west', 'purpose': 'canary', 'ticket': 'tw', 'supervisor': 's'},
            {'scope': 'far', 'purpose': 'commission', 'ticket': 'tf', 'supervisor': 's'}])
        tags = {p['ticket']: p['permit'] for p in plan['permits']}
        again = self.call('report-publish', run='fleet', scopes=['west', 'far'], permits=[
            {'scope': 'west', 'purpose': 'canary', 'ticket': 'tw', 'supervisor': 's'},
            {'scope': 'far', 'purpose': 'commission', 'ticket': 'tf', 'supervisor': 's'}])
        self.assertTrue(all(p['replayed'] for p in again['permits']))
        self.assertEqual({p['ticket']: p['permit'] for p in again['permits']}, tags)
        self.desk = Desk(self.path)
        self.assertEqual(self.call('report-permit-view', run='fleet', ticket='tw')['permit'], tags['tw'])
        listing = self.call('report-permits', run='fleet')
        self.assertEqual(sorted(p['ticket'] for p in listing['permits']), ['tf', 'tw'])
        # A changed supervisor cannot ride the same ticket.
        with self.assertRaisesRegex(Conflict, 'different authorization'):
            self.call('report-permit', run='fleet', scope='west', purpose='canary',
                      ticket='tw', supervisor='other')

    def test_floor_equality_signs_and_wrong_purpose_is_refused(self):
        self.fleet_run()
        self.call('report-publish', run='fleet', scopes=['west'])
        # Recovery at minute 3 is exactly 2/3 which meets the inclusive 1/2 floor.
        permit = self.call('report-permit', run='fleet', scope='west', purpose='canary',
                           ticket='eq', supervisor='s')
        self.assertEqual(permit['observed_recovery'], [2, 3])
        with self.assertRaisesRegex(Invalid, 'clearance purpose'):
            self.call('report-permit', run='fleet', scope='west', purpose='replay',
                      ticket='bad', supervisor='s')


class TestShardIndependence(ReportCase):
    def run_layout(self, name, worker_rows):
        self.open_run(name, ['d'], worker_rows)
        self.add_scopes(name, [scope('one', ['d'], 'canary', minimum=3)])
        self.call('freeze', run=name)
        return self.call('report-preview', run=name, scope='one')['curve']

    def test_partition_and_order_keep_the_same_timetable(self):
        traces = [row(f't{i}', elapsed, event, 'd')
                  for i, (elapsed, event) in enumerate([(0, True), (2, False), (3, True), (5, False)])]
        first = self.run_layout('p1', {'w1': traces})
        second = self.run_layout('p2', {'w1': traces[:1], 'w2': traces[1:]})
        third = self.run_layout('p3', {'w1': list(reversed(traces))})
        self.assertEqual(first, second)
        self.assertEqual(first, third)


class TestLegacyBook(ReportCase):
    def test_v2_storage_is_added_to_old_books_without_touching_v1(self):
        self.prepare()
        # Simulate a book written before the v2 contract existed.
        with self.desk.vault.transaction(write=True) as book:
            for key in ('report_previews', 'report_published', 'report_permits'):
                book['load'].pop(key, None)
        self.desk = Desk(self.path)
        # Old v1 credentials still read.
        legacy = self.release()
        self.assertIn('bulletin', legacy)
        # v2 endpoints initialize their own sections lazily.
        self.call('report-preview', run='load', scope='west')
        self.assertEqual(self.call('report-releases', run='load')['reports'], [])


if __name__ == '__main__':
    unittest.main()
