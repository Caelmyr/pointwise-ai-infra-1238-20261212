from __future__ import annotations
from dataclasses import dataclass
@dataclass(frozen=True)
class Check:
    name:str;passed:bool;detail:str
@dataclass(frozen=True)
class Report:
    subject_id:str;checks:tuple[Check,...]
    @property
    def passed(self):return all(x.passed for x in self.checks)
    def as_dict(self):return {"subject_id":self.subject_id,"passed":self.passed,"checks":[{"name":x.name,"passed":x.passed,"detail":x.detail} for x in self.checks]}
