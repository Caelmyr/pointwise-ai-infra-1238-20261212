from __future__ import annotations
from dataclasses import dataclass
@dataclass(frozen=True)
class ReplayCheck:
    name:str;passed:bool;detail:str
@dataclass(frozen=True)
class FuzzResult:
    iterations:int;checks:tuple[ReplayCheck,...]
    @property
    def passed(self):return all(x.passed for x in self.checks)
    def as_dict(self):return {"iterations":self.iterations,"passed":self.passed,"checks":[{"name":x.name,"passed":x.passed,"detail":x.detail} for x in self.checks]}
