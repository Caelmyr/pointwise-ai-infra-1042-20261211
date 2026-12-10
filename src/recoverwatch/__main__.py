import argparse
import json
from pathlib import Path
import sys

from .common import Invalid, wire
from .desk.service import Desk
from .httpd import make_server
from .workloads import bench, demo, fuzz


def sized(limit, minimum=1):
    def number(value):
        found = int(value)
        if not minimum <= found <= limit:
            raise argparse.ArgumentTypeError(f'expected an integer in [{minimum}, {limit}]')
        return found
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description='Recovery release workbench')
    parser.add_argument('--root', default='state')
    child = parser.add_subparsers(dest='mode', required=True)
    call = child.add_parser('call')
    call.add_argument('action')
    content = call.add_mutually_exclusive_group()
    content.add_argument('--data', default='{}')
    content.add_argument('--file', type=Path)
    child.add_parser('demo')
    speed = child.add_parser('bench')
    speed.add_argument('--size', type=sized(8000, 3), default=160)
    speed.add_argument('--repeats', type=sized(30), default=5)
    random = child.add_parser('fuzz')
    random.add_argument('--seed', type=int, default=42)
    random.add_argument('--rounds', type=sized(200), default=30)
    server = child.add_parser('serve')
    server.add_argument('--host', default='127.0.0.1')
    server.add_argument('--audience', choices=('staff', 'recipient'), default='staff')
    server.add_argument('--port', type=sized(65535), default=8080)
    args = parser.parse_args(argv)
    try:
        if args.mode == 'bench':
            result = bench(args.size, args.repeats)
        elif args.mode == 'fuzz':
            result = fuzz(args.seed, args.rounds)
        else:
            desk = Desk(args.root)
            if args.mode == 'serve':
                with make_server(desk, args.host, args.port, args.audience) as listener:
                    listener.serve_forever()
                return 0
            if args.mode == 'demo':
                result = demo(desk)
            else:
                raw = args.file.read_text(encoding='utf-8') if args.file else args.data
                result = desk.run(args.action, json.loads(raw))
    except (Invalid, ValueError, OSError) as exc:
        print(wire({'error': str(exc)}), file=sys.stderr)
        return 2
    print(wire(result))
    return 0


if __name__ == '__main__':
    sys.exit(main())
