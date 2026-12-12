from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ZoneDelta:
    zone_id:str;primary:Decimal;reference:Decimal|None;corrected:Decimal|None;separation:Decimal|None;state:str
    def as_dict(self)->dict[str,object]:return {"zone_id":self.zone_id,"primary":str(self.primary),
        "reference":None if self.reference is None else str(self.reference),
        "corrected":None if self.corrected is None else str(self.corrected),
        "separation":None if self.separation is None else str(self.separation),"state":self.state}
    @property
    def healthy(self)->bool:return self.state=="healthy"
@dataclass(frozen=True)
class DeltaSet:
    batch_id:str;zones:tuple[ZoneDelta,...]
    def by_zone(self)->dict[str,ZoneDelta]:return {x.zone_id:x for x in self.zones}
    @property
    def healthy_zones(self)->tuple[str,...]:return tuple(x.zone_id for x in self.zones if x.healthy)
