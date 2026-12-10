from dataclasses import dataclass

MAX_NOTE = 200


@dataclass(frozen=True, slots=True)
class Intent:
    ticket: str
    scope: str
    purpose: str
    bulletin: str | None
    supervisor: str


@dataclass(frozen=True, slots=True)
class Selection:
    status: str
    last_ticket: str | None
    limit: int
    purpose: str | None
