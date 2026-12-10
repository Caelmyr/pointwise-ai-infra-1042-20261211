from contextlib import contextmanager
from pathlib import Path
import fcntl
import json
import os
import tempfile

from .common import Invalid, wire


class Vault:
    """A single committed workbench book with cross-process writer isolation."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.state = self.directory / 'trials.json'
        self.lock = self.directory / '.book.lock'

    def read(self):
        try:
            with self.state.open(encoding='utf-8') as source:
                data = json.load(source)
        except FileNotFoundError:
            return {'version': 1, 'trials': {}}
        except (ValueError, UnicodeError) as exc:
            raise Invalid('stored trial book is corrupt') from exc
        if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('trials'), dict):
            raise Invalid('unsupported trial book format')
        return data

    def save(self, registry):
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.directory, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(wire(registry) + '\n')
                stream.flush()
                os.fsync(stream.fileno())
                os.replace(temporary, self.state)
            finally:
                temporary.unlink(missing_ok=True)
        descriptor = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    @contextmanager
    def transaction(self, write=False):
        with self.lock.open('ab') as guard:
            fcntl.flock(guard, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            book = self.read()
            yield book['trials']
            if write:
                self.save(book)
