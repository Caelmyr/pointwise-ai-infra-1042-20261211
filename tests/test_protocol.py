from pathlib import Path
import json

from recoverwatch.common import Conflict, Missing
from recoverwatch.desk.service import Desk
from recoverwatch.workloads import observation

from helpers import DeskCase


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


class TestProtocol(DeskCase):
    def example(self, name):
        with (EXAMPLES / name).open() as source:
            return json.load(source)

    def test_documented_requests_complete_an_external_readiness_cycle(self):
        self.desk.run('enroll', self.example('trial.json'))
        self.desk.run('scope-set', self.example('scope.json'))
        intake = self.desk.run('intake', self.example('page.json'))
        extra = observation('trace-c', 2, True, onset=16)
        self.stage('van-2', [extra], run='field-a')
        a_receipt = self.call('worker-close', run='field-a', worker='van-1', pages=1)
        self.call('worker-close', run='field-a', worker='van-2', pages=1)
        seal = self.call('freeze', run='field-a')
        self.desk = Desk(self.path)
        looked_up = self.call('trace-locate', run='field-a', trace='trace-a')
        page = looked_up['occurrences'][0]
        self.assertTrue(looked_up['frozen'])
        self.assertEqual(page['elapsed'], 3)
        self.assertEqual(page['page_digest'], intake['digest'])
        self.assertEqual(page['worker_receipt']['digest'], a_receipt['digest'])
        self.call('preview', run='field-a', scope='first-check')
        published = self.call('publish', run='field-a', scopes=['first-check'])['published'][0]
        issued = self.desk.run('permit', self.example('permit.json'))
        self.assertEqual(issued['freeze'], seal['freeze'])
        self.assertEqual(issued['bulletin'], published['bulletin'])

    def test_audit_freeze_refuses_stored_page_with_wrong_content(self):
        self.enroll()
        self.scope()
        for name in ('north', 'south'):
            self.stage(name, [observation(name, 3, True, 'base')])
            self.call('worker-close', run='load', worker=name, pages=1)
        with self.desk.vault.transaction(write=True) as registry:
            page = registry['load']['workers']['north']['pages']['0']['body']['rows'][0]
            page['stop'] += 1
        with self.assertRaisesRegex(Conflict, 'checksum'):
            self.call('freeze', run='load')
        self.assertFalse(self.call('progress', run='load')['frozen'])

    def test_trace_lookup_reports_unfrozen_duplicate_positions(self):
        self.enroll()
        self.stage('north', [observation('repeat', 3, True, 'base')])
        self.stage('south', [observation('repeat', 3, True, 'base')])
        results = self.call('trace-locate', run='load', trace='repeat')
        self.assertFalse(results['is_unique'])
        self.assertEqual([entry['worker'] for entry in results['occurrences']], ['north', 'south'])
        with self.assertRaisesRegex(Missing, 'not found'):
            self.call('trace-locate', run='load', trace='unknown')

    def test_milestone_reports_empty_gaps_and_multiple_same_tick_exits(self):
        self.prepare()
        self.call('preview', run='load', scope='region')
        latency = self.call('latency-view', run='load', scope='region', milestones=[2, 3, 5, 7])
        series = latency['milestones']['points']
        self.assertEqual([outcome['risk_after'] for outcome in series], [3, 2, 1, 0])
        self.assertEqual([outcome['events_since_previous'] for outcome in series], [1, 1, 0, 0])
        self.assertEqual([outcome['censored_since_previous'] for outcome in series], [0, 0, 1, 1])
        self.assertEqual(series[3]['recovery'], [1, 2])
