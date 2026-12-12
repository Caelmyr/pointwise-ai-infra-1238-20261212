from __future__ import annotations
from dataclasses import dataclass


class ReleaseError(RuntimeError):pass
class StaleRelease(ReleaseError):pass
class ReleaseConflict(ReleaseError):pass
class ReleaseMissing(ReleaseError):pass
@dataclass(frozen=True)
class AccessRecord:
    access_id:str;plan_id:str;zone_id:str;generation:str
    def as_dict(self):return {"access_id":self.access_id,"plan_id":self.plan_id,"zone_id":self.zone_id,"generation":self.generation}
