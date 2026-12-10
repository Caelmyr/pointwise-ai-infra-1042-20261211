from fractions import Fraction
import unittest

from recoverwatch.common import Invalid
from recoverwatch.latency import service as latency
from recoverwatch.traces.service import read_trace
from recoverwatch.workloads import observation


class TestLatency(unittest.TestCase):
    def curve(self, points):
        return latency.assemble([read_trace(observation(f'p-{i}', minute, event), 40)
                                 for i, (minute, event) in enumerate(points)])

    def test_sort_elapseds_with_same_tick_censor_and_event(self):
        curve = self.curve([(6, False), (3, True), (3, False), (0, True)])
        self.assertEqual([row.elapsed for row in curve.bins], [0, 3, 6])
        self.assertEqual([row.at_risk for row in curve.bins], [4, 3, 1])
        self.assertEqual((curve.bins[1].events, curve.bins[1].censors), (1, 1))
        self.assertEqual(latency.recovery_at(curve, 3), Fraction(1, 2))

    def test_empty_and_all_censored_curves(self):
        empty = self.curve([])
        self.assertIsNone(latency.overview(empty)['terminal'])
        self.assertEqual(latency.recovery_at(empty, 3), 0)
        all_censored = self.curve([(2, False), (6, False)])
        self.assertIsNone(latency.first_reaching(all_censored, Fraction(1, 10)))
        self.assertEqual(latency.overview(all_censored)['recovery'], [0, 1])

    def test_restore_checks_risk_and_complete_observations(self):
        whole = self.curve([(1, True), (2, False), (3, True)])
        self.assertEqual(latency.restore(latency.data(whole)), whole)
        blob = latency.data(whole)
        blob['bins'][1]['at_risk'] -= 1
        with self.assertRaisesRegex(Invalid, 'inconsistent'):
            latency.restore(blob)
        blob = latency.data(whole)
        blob['bins'].pop()
        with self.assertRaisesRegex(Invalid, 'not account'):
            latency.restore(blob)

    def test_inclusive_span_with_silent_minutes(self):
        curve = self.curve([(1, True), (4, True), (4, False), (9, False)])
        stats = latency.span(curve, 2, 4)
        self.assertEqual(stats['start_risk'], 3)
        self.assertEqual((stats['events'], stats['censored']), (1, 1))
        self.assertEqual(stats['end_recovery'], [1, 2])
        self.assertEqual(latency.span(curve, 5, 7)['start_risk'], 1)

    def test_exact_quantile_targets_can_be_unreached(self):
        curve = self.curve([(1, True), (4, True), (6, False)])
        self.assertEqual(latency.quantiles(curve, [[1, 3], [2, 3], [1, 1]]), [
            {'level': [1, 3], 'minutes': 1}, {'level': [2, 3], 'minutes': 4},
            {'level': [1, 1], 'minutes': None},
        ])
        with self.assertRaisesRegex(Invalid, 'duplicate'):
            latency.quantiles(curve, [[1, 2], [2, 4]])

    def test_signed_curve_comparison_and_exposure(self):
        first, last = self.curve([(1, True), (4, True)]), self.curve([(2, True), (4, False)])
        comparison = latency.compare(first, last, [0, 1, 2, 4])
        self.assertEqual(comparison['points'][1]['difference'], [-1, 2])
        self.assertEqual(comparison['points'][2]['difference'], [0, 1])
        self.assertEqual(comparison['largest_change'], 1)
        report = latency.exposure(first, 4)
        self.assertEqual(report['observed_risk_minutes'], 5)
        self.assertEqual(report['recovery_area'], [3, 2])
        self.assertIsNone(latency.exposure(first, 0)['average_recovery'])

    def test_bin_boundary_never_counts_twice(self):
        curve = self.curve([(1, True), (2, True), (2, False), (4, False)])
        report = latency.minute_bins(curve, [1, 2, 4, 5])
        self.assertEqual(report['series'], [{'from': 1, 'until': 2, 'events': 1, 'censored': 0},
                                           {'from': 2, 'until': 4, 'events': 1, 'censored': 1},
                                           {'from': 4, 'until': 5, 'events': 0, 'censored': 1}])
        with self.assertRaisesRegex(Invalid, 'unique'):
            latency.minute_bins(curve, [1, 1])
