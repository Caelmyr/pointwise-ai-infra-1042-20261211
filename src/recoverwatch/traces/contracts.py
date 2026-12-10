from dataclasses import dataclass

MAX_MINUTE = 1440
MAX_PAGES = 1024
MAX_PAGE_ROWS = 1024


@dataclass(frozen=True, slots=True)
class Trace:
    code: str
    depot: str
    fault: int
    stop: int
    outcome: str

    @property
    def elapsed(self):
        return self.stop - self.fault

    @property
    def restored(self):
        return self.outcome == 'restored'


@dataclass(frozen=True, slots=True)
class Page:
    worker: str
    number: int
    rows: tuple[Trace, ...]
