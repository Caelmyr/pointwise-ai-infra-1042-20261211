from copy import deepcopy

from recoverwatch.common import Conflict, Invalid, Missing
from recoverwatch.desk.service import Desk

from helpers import DeskCase


class TestBulletins(DeskCase):
    def setUp(self):
        super().setUp()
        self.prepare()

    def test_public_bulletin_does_not_carry_membership(self):
        preview = self.call('preview', run='load', scope='west')
        self.assertEqual(preview['membership'], ['y1', 'y2', 'y3'])
        first = self.call('publish', run='load', scopes=['west'])['published'][0]
        self.assertNotIn('membership', first)
        self.assertNotIn('digest', first)
        self.assertEqual(first['ref'], preview['ref'])
        window = self.call('release-window', run='load', scope='west', start=2, end=3)
        self.assertEqual(window['counts']['events'], 2)
        self.assertEqual(window['counts']['end_recovery'], [2, 3])

    def test_batch_validates_all_scopes_before_any_write(self):
        self.call('preview', run='load', scope='west')
        with self.assertRaisesRegex(Missing, 'not been previewed'):
            self.call('publish', run='load', scopes=['west', 'region'])
        self.assertEqual(self.call('releases', run='load')['bulletins'], [])
        with self.assertRaisesRegex(Missing, 'no published bulletin'):
            self.call('release-view', run='load', scope='west')

    def test_small_cohort_stays_private(self):
        self.enroll('less')
        self.scope('less', depots=['spur'])
        from recoverwatch.workloads import observation
        for worker, name in [('north', 'p1'), ('south', 'p2')]:
            self.stage(worker, [observation(name, 1, True, 'spur')], run='less')
            self.call('worker-close', run='less', worker=worker, pages=1)
        self.call('freeze', run='less')
        self.call('preview', run='less', scope='west')
        state = self.call('release-review', run='less')
        self.assertEqual(state['counts'], {'below-minimum': 1})
        with self.assertRaisesRegex(Invalid, 'minimum publication'):
            self.call('publish', run='less', scopes=['west'])

    def test_replay_reads_same_snapshot_after_reopen(self):
        first = self.release()
        self.desk = Desk(self.path)
        again = self.call('publish', run='load', scopes=['west'])['published'][0]
        self.assertTrue(again['replayed'])
        self.assertEqual(again['bulletin'], first['bulletin'])
        audit = self.call('release-verify', run='load', scope='west', bulletin=first['bulletin'])
        self.assertTrue(audit['verified'])
        self.assertEqual(audit['observations'], 3)
        with self.assertRaisesRegex(Conflict, 'fingerprint'):
            self.call('release-verify', run='load', scope='west', bulletin='wrong')

    def test_manifest_can_only_include_published_evidence(self):
        self.call('preview', run='load', scope='region')
        self.release()
        with self.assertRaisesRegex(Missing, 'no published bulletin'):
            self.call('release-bundle', run='load', scopes=['west', 'region'])
        bundle = self.call('release-bundle', run='load', scopes=['west'])
        self.assertTrue(self.call('bundle-verify', run='load', manifest=bundle)['verified'])
        forged = deepcopy(bundle)
        forged['entries'][0]['size'] += 1
        with self.assertRaisesRegex(Conflict, 'failed verification'):
            self.call('bundle-verify', run='load', manifest=forged)

    def test_adoption_matrix_tracks_issued_and_closed_counts(self):
        self.release()
        self.apply()
        ready = self.call('release-matrix', run='load')['lineage'][0]
        self.assertEqual((ready['ready'], ready['closed']), (1, 0))
        self.call('permit-close', run='load', ticket='t1', supervisor='line-a', outcome='performed')
        closed = self.call('release-matrix', run='load')['lineage'][0]
        self.assertEqual((closed['ready'], closed['closed']), (0, 1))
