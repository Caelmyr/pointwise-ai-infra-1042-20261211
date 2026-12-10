from fractions import Fraction
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter
import tracemalloc

from .desk.service import Desk


def observation(name, elapsed, restored, depot='wh-a', onset=10):
    return {'trace': name, 'depot': depot, 'fault': onset, 'stop': onset + elapsed,
            'outcome': 'restored' if restored else 'censored'}


def enroll(desk, run, workers):
    desk.run('enroll', {'run': run, 'build': 'fw-27', 'workers': workers, 'cutoff': 100,
                        'depots': ['wh-a']})
    desk.run('scope-set', {'run': run, 'scope': 'warehouse', 'depots': ['wh-a'], 'purpose': 'canary',
                          'deadline': 3, 'floor': [1, 2]})


def fill(desk, run, worker, pages):
    for position, rows in pages:
        desk.run('intake', {'run': run, 'worker': worker, 'page': position, 'rows': rows})
    desk.run('worker-close', {'run': run, 'worker': worker, 'pages': len(pages)})


def demo(desk):
    run = 'trial-a'
    enroll(desk, run, ['van-one', 'van-two'])
    fill(desk, run, 'van-one', [(0, [observation('fault-a', 2, True), observation('fault-b', 3, True)])])
    fill(desk, run, 'van-two', [(0, [observation('fault-c', 6, False)])])
    seal = desk.run('freeze', {'run': run})
    desk.run('preview', {'run': run, 'scope': 'warehouse'})
    release = desk.run('publish', {'run': run, 'scopes': ['warehouse']})['published'][0]
    application = {'run': run, 'scope': 'warehouse', 'purpose': 'canary', 'ticket': 'shift-4',
                   'supervisor': 'duty-a', 'bulletin': release['bulletin']}
    return {'freeze': seal['freeze'], 'bulletin': release, 'permit': desk.run('permit', application)}


def bench(size, repeats):
    times = []
    with TemporaryDirectory() as temporary:
        desk = Desk(temporary)
        for index in range(repeats):
            run = f'bench-{index}'
            enroll(desk, run, ['van'])
            rows = [observation(f'trace-{i}', i % 15, i % 3 != 0) for i in range(size)]
            pages = [(i // 512, rows[i:i + 512]) for i in range(0, size, 512)]
            fill(desk, run, 'van', pages)
            desk.run('freeze', {'run': run})
        tracemalloc.start()
        for index in range(repeats):
            start = perf_counter()
            desk.run('preview', {'run': f'bench-{index}', 'scope': 'warehouse'})
            times.append(perf_counter() - start)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    ordered = sorted(times)
    return {'observations': size, 'previews': repeats, 'observations_per_second': size * repeats / sum(times),
            'p95_ms': 1000 * ordered[(95 * repeats + 99) // 100 - 1], 'peak_bytes': peak}


def fuzz(seed, rounds):
    rng = Random(seed)
    with TemporaryDirectory() as temporary:
        desk = Desk(temporary)
        for index in range(rounds):
            run = f'fuzz-{index}'
            table = [observation(f'line-{i}', rng.randrange(0, 11), bool(rng.randrange(2)), onset=rng.randrange(0, 31))
                     for i in range(rng.randrange(5, 20))]
            rng.shuffle(table)
            enroll(desk, run, ['van-a', 'van-b'])
            boundary = rng.randrange(3, len(table))
            for name, entries in [('van-a', table[:boundary]), ('van-b', table[boundary:])]:
                groups = [entries[pos:pos + 3] for pos in range(0, len(entries), 3)]
                pages = list(enumerate(groups))
                rng.shuffle(pages)
                fill(desk, run, name, pages)
            desk.run('freeze', {'run': run})
            curve = desk.run('preview', {'run': run, 'scope': 'warehouse'})
            count = sum(row['outcome'] == 'restored' and row['stop'] - row['fault'] <= 3 for row in table)
            assert Fraction(*curve['deadline_recovery']) == Fraction(count, len(table)), (seed, index)
            assert sum(row['events'] + row['censored'] for row in curve['curve']['bins']) == len(table), (seed, index)
    return {'seed': seed, 'rounds': rounds, 'verified': rounds}
