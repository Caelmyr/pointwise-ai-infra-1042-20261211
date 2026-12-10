from copy import deepcopy
import unittest

from recoverwatch.common import Conflict, Invalid
from recoverwatch.traces import service as traces
from recoverwatch.workloads import observation


class TestTraces(unittest.TestCase):
    def setUp(self):
        self.state = {'pages': {}, 'receipt': None}

    def page(self, slot=0, entries=None, worker='a'):
        if entries is None:
            entries = [observation('low', 0, True), observation('high', 5, False)]
        return traces.read_page({'worker': worker, 'page': slot, 'rows': entries}, 25)

    def test_elapsed_uses_relative_fault_clock(self):
        forward = traces.read_trace(observation('alpha', 4, True, onset=13), 25)
        other = traces.read_trace(observation('beta', 4, False, onset=8), 25)
        self.assertEqual((forward.elapsed, other.elapsed), (4, 4))
        self.assertTrue(forward.restored)
        self.assertFalse(other.restored)
        self.assertNotEqual(forward.stop, other.stop)

    def test_too_late_and_backwards_clocks_rejected(self):
        item = observation('alpha', 4, True, onset=13)
        with self.assertRaisesRegex(Invalid, 'stop'):
            traces.read_trace(item | {'stop': 12}, 25)
        with self.assertRaisesRegex(Invalid, 'stop'):
            traces.read_trace(item | {'stop': 26}, 25)
        with self.assertRaisesRegex(Invalid, 'retained minutes'):
            traces.read_trace(item | {'stop': 1800}, 1900)

    def test_replay_ignores_row_order_and_detects_changed_outcome(self):
        posted = self.page()
        self.assertFalse(traces.upload(self.state, posted)['replayed'])
        flipped = [traces.trace_data(row) for row in reversed(posted.rows)]
        self.assertTrue(traces.upload(self.state, self.page(entries=flipped))['replayed'])
        flipped[0]['outcome'] = 'censored'
        with self.assertRaisesRegex(Conflict, 'different traces'):
            traces.upload(self.state, self.page(entries=flipped))

    def test_tail_page_missing_keeps_worker_open(self):
        traces.upload(self.state, self.page(1, [observation('x', 4, True)]))
        with self.assertRaisesRegex(Invalid, 'contiguous'):
            traces.close(self.state, 2)
        self.assertIsNone(self.state['receipt'])
        traces.upload(self.state, self.page(0))
        done = traces.close(self.state, 2)
        self.assertEqual(done['traces'], 3)
        self.assertTrue(traces.close(self.state, 2)['replayed'])
        with self.assertRaisesRegex(Conflict, 'closed'):
            traces.upload(self.state, self.page(2))

    def test_worker_fan_in_rejects_double_counted_trace(self):
        other = {'pages': {}, 'receipt': None}
        traces.upload(self.state, self.page())
        traces.upload(other, self.page(worker='b'))
        traces.close(self.state, 1)
        traces.close(other, 1)
        with self.assertRaisesRegex(Conflict, 'multiple pages'):
            list(traces.batches({'a': self.state, 'b': other}, 25))

    def test_clock_cutoff_and_bins_are_distinct(self):
        entries = [observation('p', 3, True, 'wh-a'), observation('q', 4, False, 'wh-b', onset=21)]
        traces.upload(self.state, self.page(entries=entries))
        view = traces.elapsed_profile(self.state, 25, 4)
        self.assertEqual(view['buckets'], [{'begin': 0, 'past': 4, 'restored': 1, 'censored': 0},
                                           {'begin': 4, 'past': 8, 'restored': 0, 'censored': 1}])
        self.assertEqual(traces.clock_span(self.state, 25, 'wh-b')['boundary_censors'], 1)
        self.assertEqual(traces.review(self.state, 25)['restored'], 1)

    def test_worker_audit_rejects_modified_content(self):
        traces.upload(self.state, self.page())
        traces.close(self.state, 1)
        self.assertTrue(traces.verify(self.state, 25, 'a')['has_receipt'])
        unexpected = deepcopy(self.state)
        unexpected['pages']['0']['body']['rows'][0]['stop'] += 1
        with self.assertRaisesRegex(Conflict, 'checksum'):
            traces.verify(unexpected, 25, 'a')
