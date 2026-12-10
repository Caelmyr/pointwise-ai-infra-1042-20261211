from recoverwatch.common import Conflict, Invalid
from recoverwatch.desk.service import Desk
from recoverwatch.workloads import observation

from helpers import DeskCase


class TestTrial(DeskCase):
    def test_enrollment_canonicalizes_worker_order(self):
        first = self.enroll()
        replay = self.enroll(workers=['south', 'north'], depots=['cross', 'base', 'spur'])
        self.assertTrue(replay['replayed'])
        self.assertEqual(first['workers'], replay['workers'])
        with self.assertRaisesRegex(Conflict, 'another declaration'):
            self.enroll(build='replacement')

    def test_incomplete_freeze_does_not_partially_commit(self):
        self.enroll()
        self.scope()
        self.stage('north', [observation('a', 3, True, 'base')])
        self.call('worker-close', run='load', worker='north', pages=1)
        with self.assertRaisesRegex(Invalid, 'missing receipt for south'):
            self.call('freeze', run='load')
        self.assertFalse(self.call('progress', run='load')['frozen'])
        self.assertEqual(self.call('readiness', run='load')['pending_workers'], 1)
        self.scope(deadline=5)
        self.stage('south', [observation('b', 5, True, 'base')])
        self.call('worker-close', run='load', worker='south', pages=1)
        self.assertTrue(self.call('readiness', run='load')['may_freeze'])

    def test_scope_and_receipts_freeze_across_restart(self):
        frozen = self.prepare()
        self.desk = Desk(self.path)
        replay = self.call('freeze', run='load')
        self.assertEqual(frozen['freeze'], replay['freeze'])
        self.assertTrue(replay['replayed'])
        self.assertEqual(self.call('intake-audit', run='load')['verified_freeze'], frozen['freeze'])
        with self.assertRaisesRegex(Conflict, 'frozen'):
            self.scope(deadline=5)
        self.assertTrue(self.scope()['replayed'])
        with self.assertRaisesRegex(Conflict, 'intake is closed'):
            self.stage('north', [observation('later', 13, True, 'base')], page=1)

    def test_inventory_differentiates_runs_and_depots(self):
        self.prepare()
        self.enroll('other', build='dev-2')
        self.assertEqual([row['run'] for row in self.call('trials', build='dev-2')['trials']], ['other'])
        matrix = self.call('cohort-dashboard', run='load')
        self.assertEqual([entry['observed'] for entry in matrix['cohorts']], [4, 3])
        self.assertEqual(matrix['phase'], 'frozen')
        audit = self.call('intake-audit', run='load')
        self.assertEqual([rec['traces'] for rec in audit['worker_audits']], [2, 2])

    def test_readiness_shows_internal_page_gaps(self):
        self.enroll()
        self.stage('north', [observation('c', 2, True, 'base')], page=2)
        state = self.call('readiness', run='load')
        self.assertEqual(state['worker_gaps'][0], {'worker': 'north', 'rows': 1, 'missing_page_numbers': [0, 1]})
        self.assertFalse(state['may_freeze'])

    def test_bad_depot_cannot_enter_state(self):
        self.enroll()
        with self.assertRaisesRegex(Invalid, 'not enrolled'):
            self.stage('north', [observation('c', 3, True, 'foreign')])
        status = self.call('worker-view', run='load', worker='north')
        self.assertEqual(status['pages'], 0)
        self.assertEqual(status['restored'], 0)
