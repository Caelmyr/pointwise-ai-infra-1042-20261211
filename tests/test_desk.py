from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
import json

from recoverwatch.__main__ import main
from recoverwatch.common import Invalid
from recoverwatch.desk.service import Desk
from recoverwatch.httpd import make_server
from recoverwatch.workloads import bench, demo, fuzz

from helpers import DeskCase


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


class TestDesk(DeskCase):
    @contextmanager
    def local_server(self, audience='staff'):
        with make_server(self.desk, '127.0.0.1', 0, audience) as server:
            thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
            thread.start()
            try:
                yield f'http://127.0.0.1:{server.server_port}'
            finally:
                server.shutdown()
                thread.join()

    def get(self, address, body=None):
        if body is not None:
            address += '?' + urlencode({'args': json.dumps(body)})
        with urlopen(address, timeout=2) as response:
            return json.load(response)

    def test_demo_seals_releases_and_issues(self):
        result = demo(self.desk)
        self.assertEqual(result['permit']['observed_recovery'], [2, 3])
        reopened = Desk(self.path)
        record = reopened.run('permit-view', {'run': 'trial-a', 'ticket': 'shift-4'})
        self.assertEqual(record['permit'], result['permit']['permit'])
        self.assertEqual(result['bulletin']['ref']['freeze'], result['freeze'])

    def test_cli_reads_json_file_and_reports_malformed_request(self):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(['--root', str(self.path), 'call', 'enroll', '--file', str(EXAMPLES / 'trial.json')])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout.getvalue())['run'], 'field-a')
        with redirect_stderr(stderr):
            code = main(['--root', str(self.path), 'call', 'enroll', '--data', '[]'])
        self.assertEqual(code, 2)
        self.assertIn('arguments must be an object', stderr.getvalue())

    def test_live_staff_http_registration_and_method_gate(self):
        with self.local_server() as base:
            self.assertEqual(self.get(base + '/healthz'), {'status': 'ok'})
            self.assertTrue(any(row['path'] == '/ops/permit' for row in self.get(base + '/routes')['routes']))
            with urlopen(base + '/ops/enroll', data=(EXAMPLES / 'trial.json').read_bytes(), timeout=2) as response:
                self.assertEqual(json.load(response)['build'], 'vehicle-2')
            progress = self.get(base + '/ops/progress', {'run': 'field-a'})
            self.assertFalse(progress['frozen'])
            with self.assertRaises(HTTPError) as error:
                self.get(base + '/ops/enroll')
            with error.exception as reply:
                self.assertEqual(reply.code, 405)

    def test_recipient_listener_cannot_read_internal_preview(self):
        self.prepare()
        self.call('preview', run='load', scope='region')
        self.release()
        with self.local_server('recipient') as base:
            catalog = self.get(base + '/routes')['routes']
            self.assertIn('release-view', {row['name'] for row in catalog})
            self.assertNotIn('preview', {row['name'] for row in catalog})
            bulletin = self.get(base + '/ops/release-view', {'run': 'load', 'scope': 'west'})
            self.assertNotIn('membership', bulletin)
            with self.assertRaises(HTTPError) as error:
                self.get(base + '/ops/release-view', {'run': 'load', 'scope': 'region'})
            with error.exception as response:
                self.assertEqual(response.code, 404)
            with self.assertRaises(HTTPError) as error:
                self.get(base + '/ops/scope-review', {'run': 'load', 'scope': 'region'})
            with error.exception as response:
                self.assertEqual(response.code, 404)

    def test_concurrent_publication_has_single_committed_outcome(self):
        self.prepare()
        self.call('preview', run='load', scope='west')

        def publish(_):
            separate = Desk(self.path)
            return separate.run('publish', {'run': 'load', 'scopes': ['west']})['published'][0]

        with ThreadPoolExecutor(max_workers=3) as pool:
            issued = list(pool.map(publish, range(4)))
        self.assertEqual(len({row['bulletin'] for row in issued}), 1)
        self.assertEqual(sum(not row['replayed'] for row in issued), 1)

    def test_invalid_vault_cannot_be_silently_replaced(self):
        self.enroll()
        ledger = self.path / 'trials.json'
        ledger.write_text('{')
        with self.assertRaisesRegex(Invalid, 'corrupt'):
            self.enroll(run='anything')
        self.assertEqual(ledger.read_text(), '{')

    def test_bench_and_seeded_fuzz(self):
        output = bench(14, 2)
        self.assertEqual(output['observations'], 14)
        self.assertGreater(output['p95_ms'], 0)
        self.assertGreater(output['peak_bytes'], 0)
        self.assertEqual(fuzz(91, 5), {'seed': 91, 'rounds': 5, 'verified': 5})
