from dataclasses import dataclass

MAX_PLAN_SCOPES = 24
MAX_PLAN_PERMITS = 24


@dataclass(frozen=True, slots=True)
class ReportIntent:
    scope: str
    purpose: str
    ticket: str
    supervisor: str
    bulletin: str | None
