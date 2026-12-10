from fractions import Fraction
import unittest

from recoverwatch.common import Invalid
from recoverwatch.scopes import service as scopes
from recoverwatch.traces.service import read_trace
from recoverwatch.workloads import observation


class TestScopes(unittest.TestCase):
    def setUp(self):
        self.body = {'scope': 'area', 'depots': ['b', 'a'], 'purpose': 'canary',
                     'deadline': 3, 'floor': [2, 4], 'minimum': 3}
        self.rows = [read_trace(observation(name, elapsed, event, depot, onset), 30)
                     for name, elapsed, event, depot, onset in [('z', 2, True, 'a', 10),
                         ('n', 4, False, 'a', 10), ('m', 2, True, 'b', 10), ('q', 1, True, 'c', 4)]]

    def make(self, **changes):
        return scopes.read(self.body | changes)

    def test_exact_threshold_and_canonical_revision(self):
        first = self.make()
        same = self.make(depots=['a', 'b'], floor=[1, 2])
        self.assertEqual(first.floor, Fraction(1, 2))
        self.assertEqual(scopes.revision(first), scopes.revision(same))
        self.assertNotEqual(scopes.revision(first), scopes.revision(self.make(deadline=4)))

    def test_reject_inexact_or_malformed_threshold(self):
        for ratio in ([1, 0], [2, 1], [True, 2], [.5, 1], [1, 2, 3]):
            with self.subTest(ratio=ratio), self.assertRaises(Invalid):
                self.make(floor=ratio)

    def test_member_sort_and_excluded_depot(self):
        selected = scopes.members(self.make(), list(reversed(self.rows)))
        self.assertEqual([trace.code for trace in selected], ['m', 'n', 'z'])
        view = scopes.count_for(self.make(depots=['a', 'missing']), self.rows)
        self.assertEqual(view['selected'], 2)
        self.assertEqual(view['silent_depots'], ['missing'])
        self.assertFalse(view['qualifies'])

    def test_coverage_uses_absolute_clock_and_handles_ties(self):
        snapshot = scopes.coverage_over_time(self.make(), self.rows, [11, 12, 18])
        self.assertEqual(snapshot['earliest_ready_clock'], 14)
        self.assertEqual([row['observed'] for row in snapshot['coverage']], [0, 2, 3])
        self.assertEqual([row['remaining_to_minimum'] for row in snapshot['coverage']], [3, 1, 0])
        self.assertEqual(snapshot['coverage'][1]['depot_count'], 2)

    def test_roster_has_independent_missing_counts(self):
        narrow = self.make(scope='narrow', depots=['b'])
        roster = scopes.roster_report([narrow, self.make()], self.rows)
        self.assertEqual(roster['unassigned_traces'], 1)
        self.assertEqual([row['missing_for_minimum'] for row in roster['cohorts']], [0, 2])

    def test_proposed_revision_describes_changes(self):
        before = self.make()
        after = self.make(depots=['a', 'c'], floor=[4, 5], purpose='replay', deadline=7)
        view = scopes.structural_change(before, after)
        self.assertEqual(view['add_depots'], ['c'])
        self.assertEqual(view['remove_depots'], ['b'])
        self.assertTrue(view['purpose_changed'])
        self.assertEqual(view['deadline_change'], 4)
        self.assertEqual(view['rate_floor_before'], [1, 2])

    def test_unknown_depot_cannot_be_selected(self):
        with self.assertRaisesRegex(Invalid, 'unenrolled'):
            scopes.validate_depots(self.make(), ['b', 'c'])
        known = scopes.enrollment_view([self.make()], ['a', 'b', 'c'])
        self.assertEqual(known['unassigned'], ['c'])
        self.assertEqual(scopes.select_for_purpose([self.make()], 'replay'), [])
