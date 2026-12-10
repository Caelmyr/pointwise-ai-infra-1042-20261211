from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    method: str
    label: str
    run: Callable[[dict, dict], dict]

    def metadata(self):
        return {'name': self.name, 'method': self.method, 'path': f'/ops/{self.name}', 'label': self.label}
