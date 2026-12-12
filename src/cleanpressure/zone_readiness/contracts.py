from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ZoneState:
    zone_id:str;ready:bool;delta:Decimal|None;reasons:tuple[str,...]
    def as_dict(self):return {"zone_id":self.zone_id,"ready":self.ready,
        "delta":None if self.delta is None else str(self.delta),"reasons":list(self.reasons)}
@dataclass(frozen=True)
class ReadinessReport:
    batch_id:str;zones:tuple[ZoneState,...]
    @property
    def ready_zones(self)->tuple[str,...]:return tuple(x.zone_id for x in self.zones if x.ready)
    @property
    def sealed_zones(self)->tuple[str,...]:return tuple(x.zone_id for x in self.zones if not x.ready)
    @property
    def complete(self)->bool:return bool(self.zones) and not self.sealed_zones
    def by_zone(self)->dict[str,ZoneState]:return {x.zone_id:x for x in self.zones}
