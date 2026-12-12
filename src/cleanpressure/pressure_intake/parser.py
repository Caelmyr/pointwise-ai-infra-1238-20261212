from __future__ import annotations
from decimal import Decimal,InvalidOperation
from typing import Any,Iterable
from .contracts import *
def text(v)->str:return "" if v is None else str(v).strip()
def number(v)->Decimal|None:
    if v is None or text(v).lower() in {"","-","n/a","null"}:return None
    try:d=Decimal(text(v))
    except InvalidOperation as exc:raise PressureError("number") from exc
    if not d.is_finite():raise PressureError("finite")
    return d
def parse(row:dict[str,Any])->PressureReading:
    batch=text(row.get("batch_id"));zone=text(row.get("zone_id"))
    if not batch or not zone:raise PressureError("identity")
    main=number(row.get("main_pa"));corr=number(row.get("corridor_pa"))
    if main is None or corr is None:raise PressureError("main_missing")
    ref=number(row.get("reference_delta_pa"));rev=int(row.get("revision",1))
    if rev<1:raise PressureError("revision")
    return PressureReading(batch,zone,main,corr,ref,rev,text(row.get("source")) or "sensor")
def reconcile(rows:Iterable[PressureReading]):
    buckets={}
    for row in rows:buckets.setdefault(row.key(),[]).append(row)
    chosen=[];problems=[]
    for key,items in sorted(buckets.items()):
        items.sort(key=lambda x:x.revision,reverse=True);latest=items[0]
        peers=[x for x in items if x.revision==latest.revision]
        if len({(x.main_pa,x.corridor_pa,x.reference_delta_pa) for x in peers})>1:
            problems.append(("/".join(key),"same_revision_conflict"));continue
        chosen.append(latest)
    chosen.sort(key=lambda x:(x.batch_id,x.zone_id))
    return tuple(chosen),tuple(sorted(set(problems)))
class PressureIntake:
    def ingest(self,rows:Iterable[dict[str,Any]])->PressureBatch:
        parsed=[];issues=[];count=0;batch=""
        for count,row in enumerate(rows,1):
            try:parsed.append(parse(row));batch=parsed[-1].batch_id
            except Exception as exc:issues.append(PressureProblem(count,text(row.get("zone_id")) or None,"invalid_reading",str(exc)))
        readings,problems=reconcile(parsed)
        for i,(identity,code) in enumerate(problems,1):issues.append(PressureProblem(count+i,identity.split("/")[1],code,identity))
        return PressureBatch(batch,readings,tuple(issues),count)
    def by_zone(self,batch:PressureBatch)->dict[str,PressureReading]:
        return {x.zone_id:x for x in batch.readings}
    def primary_values(self,batch:PressureBatch)->dict[str,Decimal]:
        return {x.zone_id:x.primary_delta for x in batch.readings}
    def reference_values(self,batch:PressureBatch)->dict[str,Decimal|None]:
        return {x.zone_id:x.reference_delta_pa for x in batch.readings}
    def missing_reference(self,batch:PressureBatch)->tuple[str,...]:
        return tuple(x.zone_id for x in batch.readings if not x.has_reference)
    def conflict_map(self,batch:PressureBatch)->dict[str,list[str]]:
        result={}
        for issue in batch.problems:
            if issue.zone_id:result.setdefault(issue.zone_id,[]).append(issue.code)
        return result
    def source_counts(self,batch:PressureBatch)->dict[str,int]:
        counts={}
        for reading in batch.readings:counts[reading.source]=counts.get(reading.source,0)+1
        return dict(sorted(counts.items()))
    def revision_map(self,batch:PressureBatch)->dict[str,int]:
        return {x.zone_id:x.revision for x in batch.readings}
    def reading_report(self,batch:PressureBatch)->dict[str,object]:
        zones={}
        for reading in batch.readings:
            zones[reading.zone_id]={
                "main_pa":str(reading.main_pa),
                "corridor_pa":str(reading.corridor_pa),
                "primary_delta":str(reading.primary_delta),
                "reference_delta":None if reading.reference_delta_pa is None else str(reading.reference_delta_pa),
                "separation":None if reading.separation is None else str(reading.separation),
                "revision":reading.revision,
                "source":reading.source,
            }
        return {"batch_id":batch.batch_id,"rows":batch.rows,"zones":zones,
            "blocked":sorted(batch.blocked_zones),"missing_reference":list(self.missing_reference(batch))}
    def canonical_lines(self,batch:PressureBatch)->tuple[str,...]:
        return tuple(f"{x.zone_id}:{x.primary_delta}:{x.reference_delta_pa}" for x in sorted(batch.readings,key=lambda y:y.zone_id))
    def zone_count(self,batch:PressureBatch)->int:return len(batch.zones)
    def validation_packet(self,batch:PressureBatch)->dict[str,object]:
        zones={}
        for reading in batch.readings:
            zones[reading.zone_id]={
                "main":str(reading.main_pa),
                "corridor":str(reading.corridor_pa),
                "delta":str(reading.primary_delta),
                "reference":None if reading.reference_delta_pa is None else str(reading.reference_delta_pa),
                "revision":reading.revision,
                "source":reading.source,
            }
        return {"batch_id":batch.batch_id,"row_count":batch.rows,"zone_count":self.zone_count(batch),
            "missing_reference":list(self.missing_reference(batch)),"blocked":sorted(batch.blocked_zones),
            "zones":zones,"sources":self.source_counts(batch)}
    def zone_deltas(self,batch:PressureBatch)->tuple[str,...]:
        return tuple(f"{x.zone_id}:{x.primary_delta}" for x in batch.readings)
    def validation_report(self,batch:PressureBatch)->dict[str,object]:
        zones={}
        for reading in batch.readings:
            zones[reading.zone_id]={
                "main_pa":str(reading.main_pa),
                "corridor_pa":str(reading.corridor_pa),
                "primary_delta":str(reading.primary_delta),
                "reference_delta":None if reading.reference_delta_pa is None else str(reading.reference_delta_pa),
                "missing_reference":not reading.has_reference,
                "source":reading.source,
                "revision":reading.revision,
            }
        return {"batch_id":batch.batch_id,"rows":batch.rows,"zone_count":len(zones),
            "blocked":sorted(batch.blocked_zones),"missing":list(self.missing_reference(batch)),"zones":zones}
    def blocked_ranges(self,batch:PressureBatch)->dict[str,list[str]]:return self.conflict_map(batch)
    def summary_lines(self,batch:PressureBatch)->tuple[str,...]:
        return tuple(f"{z}:{v}" for z,v in self.primary_values(batch).items())
    def complete(self,batch:PressureBatch)->bool:return bool(batch.readings) and not self.missing_reference(batch)
    def has_conflicts(self,batch:PressureBatch)->bool:return bool(batch.blocked_zones)
