from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import json

from .common import Conflict, Invalid, Missing, wire


MAX_BODY = 2_000_000
PUBLIC_ACTIONS = {'release-view', 'release-window', 'releases', 'release-verify',
                  'release-bundle', 'bundle-verify',
                  'report-view', 'report-releases', 'report-verify'}


def make_server(desk, host, port, audience='staff'):
    if audience not in {'staff', 'recipient'}:
        raise Invalid('unknown listener audience')
    readable = desk.tools if audience == 'staff' else {
        name: operation for name, operation in desk.tools.items() if name in PUBLIC_ACTIONS
    }
    class Endpoint(BaseHTTPRequestHandler):
        def do_GET(self):
            self.answer()

        def do_POST(self):
            self.answer()

        def parse(self, query):
            if self.command == 'GET':
                args = parse_qs(query, max_num_fields=1, keep_blank_values=True)
                return json.loads(args.get('args', ['{}'])[0])
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 <= size <= MAX_BODY:
                raise Invalid('invalid content length')
            return json.loads(self.rfile.read(size) or b'{}')

        def answer(self):
            parts = urlsplit(self.path)
            try:
                if parts.path == '/healthz' and self.command == 'GET':
                    result = desk.run('healthz')
                elif parts.path == '/routes' and self.command == 'GET':
                    result = {'routes': [operation.metadata() for operation in readable.values()]}
                else:
                    action = parts.path.removeprefix('/ops/')
                    operation = readable.get(action) if parts.path.startswith('/ops/') else None
                    if operation is None:
                        raise Missing('unknown workbench endpoint')
                    if self.command != operation.method:
                        status, result = 405, {'error': f'use {operation.method} for this operation'}
                        self.json_reply(status, result)
                        return
                    result = desk.run(action, self.parse(parts.query))
                status = 200
            except Missing as exc:
                status, result = 404, {'error': str(exc)}
            except Conflict as exc:
                status, result = 409, {'error': str(exc)}
            except (Invalid, ValueError, UnicodeError) as exc:
                status, result = 400, {'error': str(exc)}
            self.json_reply(status, result)

        def json_reply(self, status, body):
            raw = wire(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, template, *arguments):
            return

    return ThreadingHTTPServer((host, port), Endpoint)
