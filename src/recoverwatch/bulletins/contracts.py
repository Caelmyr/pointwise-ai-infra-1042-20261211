from dataclasses import dataclass

MAX_RELEASE_SCOPES = 24


@dataclass(frozen=True, slots=True)
class Reference:
    run: str
    freeze: str
    scope: str
    revision: str
