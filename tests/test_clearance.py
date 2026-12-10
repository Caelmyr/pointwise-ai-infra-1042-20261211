from recoverwatch.common import Conflict, Invalid, Missing
from recoverwatch.desk.service import Desk

from helpers import DeskCase


class TestClearance(DeskCase):
    def setUp(self):
        super().setUp()
        self.freeze = self.prepare()['freeze']

    def test_private_preview_cannot_issue_permit(self):
        self.call('preview', run='load', scope='west')
        with self.assertRaisesRegex(Missing, 'no published bulletin'):
            self.apply()
        self.assertEqual(self.call('permits', run='load')['permits'], [])
        released = self.release()
        self.assertEqual(self.apply()['bulletin'], released['bulletin'])

    def test_scope_must_match_requested_purpose(self):
        self.release()
        with self.assertRaisesRegex(Invalid, 'clearance purpose'):
            self.apply(purpose='replay')
        with self.assertRaisesRegex(Missing, 'no published'):
            self.apply(scope='region', purpose='replay')

    def test_threshold_equality_and_exact_provenance(self):
        regional = self.release('region')
        permit = self.apply(scope='region', purpose='replay', bulletin=regional['bulletin'])
        self.assertEqual(permit['observed_recovery'], [1, 2])
        self.assertEqual(permit['freeze'], self.freeze)
        self.assertTrue(self.call('permit-verify', run='load', ticket='t1')['verified'])
        with self.assertRaisesRegex(Conflict, 'differs'):
            self.apply(scope='region', purpose='replay', bulletin='a' * 64)

    def test_gate_check_does_not_consume_ticket(self):
        self.release()
        preview = self.apply('gate-check')
        self.assertEqual(preview['ticket'], 't1')
        with self.assertRaisesRegex(Missing, 'unknown clearance ticket'):
            self.call('permit-view', run='load', ticket='t1')
        self.assertFalse(self.apply()['replayed'])

    def test_ticket_replay_rejects_changed_supervisor(self):
        self.release()
        first = self.apply()
        self.desk = Desk(self.path)
        second = self.apply()
        self.assertTrue(second['replayed'])
        self.assertEqual(second['permit'], first['permit'])
        with self.assertRaisesRegex(Conflict, 'different authorization'):
            self.apply(supervisor='other')

    def test_close_requires_assigned_supervisor_and_withdrawal_note(self):
        self.release()
        self.apply()
        with self.assertRaisesRegex(Conflict, 'different supervisor'):
            self.call('permit-close', run='load', ticket='t1', supervisor='other', outcome='performed')
        with self.assertRaisesRegex(Invalid, 'requires a note'):
            self.call('permit-close', run='load', ticket='t1', supervisor='line-a', outcome='withdrawn')
        body = {'run': 'load', 'ticket': 't1', 'supervisor': 'line-a', 'outcome': 'withdrawn', 'note': 'vehicle sold'}
        self.assertEqual(self.desk.run('permit-close', body)['status'], 'closed')
        self.assertTrue(self.desk.run('permit-close', body)['replayed'])
        expect = self.call('scope-queue', run='load', scope='west')
        self.assertEqual(expect['withdrawn'], 1)
        self.assertEqual(expect['queue'][0]['margin'], [1, 6])

    def test_supervisor_worklist_and_cursor(self):
        self.release()
        self.apply()
        self.apply(ticket='t2', supervisor='line-b')
        self.apply(ticket='t3')
        page = self.call('permits', run='load', limit=1, purpose='canary')
        self.assertEqual(page['next_ticket'], 't1')
        after = self.call('permits', run='load', limit=1, last_ticket='t1', status='ready')
        self.assertEqual(after['next_ticket'], 't2')
        queue = self.call('worklist', run='load', supervisor='line-a')
        self.assertEqual(queue['planned']['canary'], 2)
        self.assertEqual(queue['tickets'], ['t1', 't3'])
