from __future__ import annotations
from dataclasses import dataclass,field
from decimal import Decimal


class PressureError(ValueError):pass
@dataclass(frozen=True)
class PressureReading:
    batch_id:str;zone_id:str;main_pa:Decimal;corridor_pa:Decimal;reference_delta_pa:Decimal|None
    revision:int;source:str
    @property
    def primary_delta(self)->Decimal:return self.main_pa-self.corridor_pa
    def key(self)->tuple[str,str,str]:return (self.batch_id,self.zone_id,self.source)
    @property
    def has_reference(self)->bool:return self.reference_delta_pa is not None
    @property
    def separation(self)->Decimal|None:
        return None if self.reference_delta_pa is None else abs(self.primary_delta-self.reference_delta_pa)
@dataclass(frozen=True)
class PressureProblem:
    row:int;zone_id:str|None;code:str;detail:str
@dataclass(frozen=True)
class PressureBatch:
    batch_id:str;readings:tuple[PressureReading,...]=field(default_factory=tuple)
    problems:tuple[PressureProblem,...]=field(default_factory=tuple);rows:int=0
    @property
    def blocked_zones(self)->frozenset[str]:return frozenset(x.zone_id for x in self.problems if x.zone_id and x.code!="duplicate_ignored")
    @property
    def zones(self)->tuple[str,...]:return tuple(sorted({x.zone_id for x in self.readings}))
