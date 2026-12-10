from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from recoverwatch.desk.service import Desk
from recoverwatch.workloads import observation


class DeskCase(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.desk = Desk(self.path)

    def call(self, operation, **data):
        return self.desk.run(operation, data)

    def enroll(self, run='load', **changes):
        base = {'run': run, 'build': 'car-4', 'workers': ['north', 'south'],
                'depots': ['base', 'cross', 'spur'], 'cutoff': 60}
        return self.desk.run('enroll', base | changes)

    def scope(self, run='load', scope='west', **changes):
        base = {'run': run, 'scope': scope, 'depots': ['base'], 'purpose': 'canary',
                'deadline': 3, 'floor': [1, 2]}
        return self.desk.run('scope-set', base | changes)

    def stage(self, worker, items, page=0, run='load'):
        return self.call('intake', worker=worker, run=run, page=page, rows=items)

    def prepare(self, run='load'):
        self.enroll(run)
        self.scope(run)
        self.scope(run, 'region', depots=['base', 'cross'], purpose='replay')
        self.stage('north', [observation('y1', 2, True, 'base'), observation('y2', 3, True, 'base')], run=run)
        self.stage('south', [observation('y3', 4, False, 'base'), observation('y4', 6, False, 'cross')], run=run)
        for worker in ('north', 'south'):
            self.call('worker-close', run=run, worker=worker, pages=1)
        return self.call('freeze', run=run)

    def release(self, scope='west', run='load'):
        self.call('preview', run=run, scope=scope)
        return self.call('publish', run=run, scopes=[scope])['published'][0]

    def apply(self, operation='permit', ticket='t1', **changes):
        raw = {'run': 'load', 'scope': 'west', 'purpose': 'canary', 'supervisor': 'line-a', 'ticket': ticket}
        return self.desk.run(operation, raw | changes)
