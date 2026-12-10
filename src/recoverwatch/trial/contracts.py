from dataclasses import dataclass

MAX_WORKERS = 48
MAX_SCOPES = 80
MAX_OBSERVATIONS = 60000


@dataclass(frozen=True, slots=True)
class Trial:
    name: str
    build: str
    depots: tuple[str, ...]
    workers: tuple[str, ...]
    cutoff: int
