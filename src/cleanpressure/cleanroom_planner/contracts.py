from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class ReleaseAction:
    zone_id:str;delta_pa:Decimal;action:str="open_clean_zone"
    def as_dict(self):return {"zone_id":self.zone_id,"delta_pa":str(self.delta_pa),"action":self.action}
@dataclass(frozen=True)
class ReleasePlan:
    plan_id:str;batch_id:str;generation:str;strategy:str;actions:tuple[ReleaseAction,...]
    sealed_zones:tuple[str,...];state:str
    @property
    def applicable(self)->bool:return bool(self.actions)
    @property
    def released_zones(self)->tuple[str,...]:return tuple(x.zone_id for x in self.actions)
    def zones(self)->dict[str,str]:return {x.zone_id:x.action for x in self.actions}
    def as_dict(self)->dict[str,object]:return {"plan_id":self.plan_id,"batch_id":self.batch_id,
        "generation":self.generation,"strategy":self.strategy,
        "actions":[{"zone_id":x.zone_id,"delta_pa":str(x.delta_pa),"action":x.action} for x in self.actions],
        "sealed_zones":list(self.sealed_zones),"state":self.state}
    def zone_map(self)->dict[str,str]:return {x.zone_id:x.action for x in self.actions}
    @classmethod
    def from_dict(cls,p:dict[str,Any])->"ReleasePlan":
        return cls(str(p["plan_id"]),str(p["batch_id"]),str(p["generation"]),str(p["strategy"]),
            tuple(ReleaseAction(str(x["zone_id"]),Decimal(str(x["delta_pa"])),str(x["action"])) for x in p["actions"]),
            tuple(p["sealed_zones"]),str(p["state"]))
