from fractions import Fraction
import unittest

from recoverwatch.common import Invalid
from recoverwatch.survival import service as survival
from recoverwatch.traces.service import read_trace
from recoverwatch.workloads import observation


def trace(name, elapsed, restored, onset=10):
    return read_trace(observation(name, elapsed, restored, onset=onset), 100)


class TestSurvival(unittest.TestCase):
    def build(self, entries):
        return survival.assemble([trace(name, elapsed, event, onset=10 + index)
                                  for index, (name, elapsed, event) in enumerate(entries)])

    def test_censor_still_counts_in_the_minute_risk_set(self):
        curve = self.build([('a', 3, True), ('b', 1, False), ('c', 6, False)])
        self.assertEqual([(r.minute, r.at_risk, r.recovered, r.censored) for r in curve.rows],
                         [(1, 3, 0, 1), (3, 2, 1, 0), (6, 1, 0, 1)])
        # Censor-only minutes carry a factor of one and never lower survival.
        self.assertEqual(curve.rows[0].unrecovered, Fraction(1))
        self.assertEqual(curve.rows[2].unrecovered, Fraction(1))
        self.assertEqual(survival.recovery_at(curve, 3), Fraction(1, 2))

    def test_simultaneous_recovery_and_censor_share_the_risk_denominator(self):
        curve = self.build([('a', 3, True), ('b', 3, False), ('c', 6, False)])
        row = curve.rows[0]
        self.assertEqual((row.at_risk, row.recovered, row.censored), (3, 1, 1))
        self.assertEqual(row.unrecovered, Fraction(2, 3))
        self.assertEqual(survival.recovery_at(curve, 3), Fraction(1, 3))
        self.assertEqual(survival.survival_at(curve, 3), Fraction(2, 3))

    def test_minute_zero_recovery_and_later_censor(self):
        curve = self.build([('a', 0, True), ('b', 2, False)])
        self.assertEqual(curve.rows[0].minute, 0)
        self.assertEqual((curve.rows[0].at_risk, curve.rows[0].recovery), (2, Fraction(1, 2)))
        self.assertEqual(survival.recovery_at(curve, 0), Fraction(1, 2))
        # The later censor cannot change the recovery probability.
        self.assertEqual(survival.recovery_at(curve, 5), Fraction(1, 2))
        self.assertEqual(survival.survival_at(curve, 5), Fraction(1, 2))

    def test_all_censored_range_never_recovers(self):
        curve = self.build([('a', 1, False), ('b', 4, False)])
        self.assertEqual(survival.recovery_at(curve, 9), Fraction(0))
        self.assertEqual(survival.survival_at(curve, 9), Fraction(1))

    def test_exact_fraction_roundtrip_and_tamper_detection(self):
        curve = self.build([('a', 3, True), ('b', 3, False), ('c', 6, False)])
        self.assertEqual(survival.restore(survival.data(curve)), curve)
        blob = survival.data(curve)
        blob['rows'][0]['unrecovered'] = [1, 2]
        with self.assertRaisesRegex(Invalid, 'risk set'):
            survival.restore(blob)
        blob = survival.data(curve)
        blob['rows'][0]['at_risk'] = 2
        with self.assertRaisesRegex(Invalid, 'inconsistent'):
            survival.restore(blob)

    def test_worker_partition_does_not_change_the_table(self):
        left = self.build([('a', 2, True), ('b', 4, False), ('c', 5, True)])
        right = self.build([('c', 5, True), ('a', 2, True), ('b', 4, False)])
        self.assertEqual(survival.data(left), survival.data(right))


if __name__ == '__main__':
    unittest.main()
