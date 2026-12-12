from __future__ import annotations
from dataclasses import dataclass


class AccessError(RuntimeError):pass
class StaleAccessError(AccessError):pass
class AccessConflictError(AccessError):pass
@dataclass(frozen=True)
class GateReceipt:
    plan_id:str;zones:tuple[str,...];replayed:bool
    def as_dict(self):return {"plan_id":self.plan_id,"zones":list(self.zones),"replayed":self.replayed}
