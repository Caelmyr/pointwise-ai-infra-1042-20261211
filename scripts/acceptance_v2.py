#!/usr/bin/env python3
"""Acceptance rerun for the v2 recovery contract.

Run with:

    PYTHONPATH=src python3 scripts/acceptance_v2.py

It reproduces, against a fresh throwaway vault:

1. The numeric acceptance on a single scope with two workers and different
   absolute fault starts: a censor at minute 1 (recovery 1/2, permit signed)
   then the same censor moved to minute 3 (recovery 1/3, permit refused).
2. The West / Metro / Far publication plan: Metro is withheld by the
   single-trace difference rule while West and Far deliver, including a
   restarted second dispatch, recipient visibility and idempotent permits.
"""

import sys
import tempfile
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from recoverwatch.desk.service import Desk  # noqa: E402


def observation(trace, elapsed, restored, depot, onset):
    return {'trace': trace, 'depot': depot, 'fault': onset,
            'stop': onset + elapsed, 'outcome': 'restored' if restored else 'censored'}


def scope(scope, depots, purpose, deadline=3, floor=(1, 2), minimum=3):
    return {'scope': scope, 'depots': depots, 'purpose': purpose,
            'deadline': deadline, 'floor': list(floor), 'minimum': minimum}


def open_run(desk, run, depots, pages):
    workers = sorted(pages)
    desk.run('enroll', {'run': run, 'build': 'fw-31', 'workers': workers,
                        'depots': depots, 'cutoff': 120})
    for worker, rows in pages.items():
        desk.run('intake', {'run': run, 'worker': worker, 'page': 0, 'rows': rows})
        desk.run('worker-close', {'run': run, 'worker': worker, 'pages': 1})


def numeric_case(desk, run, censor_minute):
    open_run(desk, run, ['wh'], {
        'w1': [observation('r1', 3, True, 'wh', 10),
               observation('r2', censor_minute, False, 'wh', 22)],
        'w2': [observation('r3', 6, False, 'wh', 34)],
    })
    desk.run('scope-set', {'run': run} | scope('only', ['wh'], 'canary'))
    desk.run('freeze', {'run': run})
    preview = desk.run('report-preview', {'run': run, 'scope': 'only'})
    plan = desk.run('report-publish', {'run': run, 'scopes': ['only'], 'permits': [
        {'scope': 'only', 'purpose': 'canary', 'ticket': 't', 'supervisor': 'duty'}]})
    return preview, plan


def main():
    with tempfile.TemporaryDirectory() as folder:
        desk = Desk(folder)

        preview_a, plan_a = numeric_case(desk, 'case-a', 1)
        assert preview_a['deadline_recovery'] == [1, 2], preview_a['deadline_recovery']
        assert len(plan_a['permits']) == 1 and plan_a['denied_permits'] == [], plan_a
        print('case A (censor minute 1): recovery 1/2, permit signed ............ OK')

        preview_b, plan_b = numeric_case(desk, 'case-b', 3)
        assert preview_b['deadline_recovery'] == [1, 3], preview_b['deadline_recovery']
        assert plan_b['permits'] == [] and plan_b['denied_permits'][0]['ticket'] == 't', plan_b
        assert plan_b['published'][0]['scope'] == 'only', 'floor-failing report still publishes'
        print('case B (censor minute 3): recovery 1/3, permit refused ........... OK')

        open_run(desk, 'fleet', ['west', 'metro', 'far'], {
            'w1': [observation('west-1', 2, True, 'west', 11),
                   observation('west-2', 3, True, 'west', 12),
                   observation('west-3', 4, False, 'west', 13)],
            'w2': [observation('metro-extra', 5, False, 'metro', 14),
                   observation('far-1', 2, True, 'far', 21),
                   observation('far-2', 3, True, 'far', 22),
                   observation('far-3', 4, False, 'far', 23)],
        })
        for definition in (scope('west', ['west'], 'canary'),
                           scope('metro', ['west', 'metro'], 'replay'),
                           scope('far', ['far'], 'commission')):
            desk.run('scope-set', {'run': 'fleet'} | definition)
        desk.run('freeze', {'run': 'fleet'})
        for name in ('west', 'metro', 'far'):
            desk.run('report-preview', {'run': 'fleet', 'scope': name})
        plan = desk.run('report-publish', {'run': 'fleet',
                                           'scopes': ['metro', 'far', 'west'],
                                           'permits': [
                                               {'scope': 'west', 'purpose': 'canary',
                                                'ticket': 'tw', 'supervisor': 's'},
                                               {'scope': 'metro', 'purpose': 'replay',
                                                'ticket': 'tm', 'supervisor': 's'},
                                               {'scope': 'far', 'purpose': 'commission',
                                                'ticket': 'tf', 'supervisor': 's'}]})
        published = sorted(item['scope'] for item in plan['published'])
        assert published == ['far', 'west'], published
        assert plan['withheld'] == [
            {'scope': 'metro', 'reason': 'single-trace membership difference blocked',
             'conflicts_with': 'west', 'difference_size': 1}], plan['withheld']
        assert sorted(p['ticket'] for p in plan['permits']) == ['tf', 'tw']
        assert plan['denied_permits'] == [
            {'ticket': 'tm', 'scope': 'metro',
             'reason': 'scope report withheld by membership protection'}], plan['denied_permits']
        print('fleet plan: West + Far delivered, Metro withheld .................. OK')

        # Restart, then a second dispatch must keep honoring the history.
        desk = Desk(folder)
        second = desk.run('report-publish', {'run': 'fleet',
                                             'scopes': ['west', 'metro', 'far']})
        assert all(item['replayed'] for item in second['published'])
        assert [item['scope'] for item in second['withheld']] == ['metro']
        catalog = desk.run('report-releases', {'run': 'fleet'})['reports']
        assert sorted(item['scope'] for item in catalog) == ['far', 'west']
        assert all('membership' not in item for item in catalog)
        print('restarted second dispatch: replay safe, Metro still blocked ...... OK')

        # Recipient and clearance surfaces cannot reach the withheld credential.
        metro = desk.run('report-review', {'run': 'fleet'})
        state = {entry['scope']: entry['state'] for entry in metro['scopes']}
        assert state['metro'] == 'private-preview', state
        try:
            desk.run('report-view', {'run': 'fleet', 'scope': 'metro'})
            raise AssertionError('withheld report must not be externally readable')
        except Exception as exc:
            assert 'no published v2 report' in str(exc)
        try:
            desk.run('report-permit-view', {'run': 'fleet', 'ticket': 'tm'})
            raise AssertionError('withheld permit must not exist')
        except Exception as exc:
            assert 'unknown v2 clearance ticket' in str(exc)
        west_permit = desk.run('report-permit-view', {'run': 'fleet', 'ticket': 'tw'})
        assert Fraction(*west_permit['observed_recovery']) == Fraction(2, 3)
        assert desk.run('report-permit-verify', {'run': 'fleet', 'ticket': 'tw'})['verified']
        print('withheld report stays internal; issued permits verify ............ OK')

    print('\nAll v2 acceptance checks passed.')


if __name__ == '__main__':
    main()
