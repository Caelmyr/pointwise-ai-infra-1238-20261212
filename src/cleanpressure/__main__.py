from __future__ import annotations
import argparse,json,tempfile,os
from pathlib import Path
from .app import CleanPressureApplication
from .http_api import serve
def emit(x):print(json.dumps(x,ensure_ascii=False,indent=2,sort_keys=True))
def main():
    p=argparse.ArgumentParser(prog="python -m cleanpressure");s=p.add_subparsers(dest="cmd",required=True)
    d=s.add_parser("demo");d.add_argument("--db",default="")
    b=s.add_parser("bench");b.add_argument("--items",type=int,default=2000)
    f=s.add_parser("fuzz");f.add_argument("--iterations",type=int,default=40)
    v=s.add_parser("serve");v.add_argument("--db",default="var/cleanpressure.sqlite3");v.add_argument("--host",default="127.0.0.1");v.add_argument("--port",type=int,default=int(os.environ.get("CLEANPRESSURE_PORT","24631")))
    a=p.parse_args()
    if a.cmd=="bench":
        with CleanPressureApplication() as app:emit(app.replay_tool().bench(a.items))
        return 0
    if a.cmd=="fuzz":
        with CleanPressureApplication() as app:r=app.replay_tool().fuzz(a.iterations);emit(r.as_dict());return 0 if r.passed else 1
    if a.cmd=="serve":
        with CleanPressureApplication(a.db) as app:app.bootstrap("v1");serve(app,a.host,a.port)
        return 0
    with tempfile.TemporaryDirectory(prefix="cleanpressure-") as td:
        db=a.db or str(Path(td)/"clean.sqlite3")
        with CleanPressureApplication(db) as app:emit(app.demo())
    return 0
if __name__=="__main__":raise SystemExit(main())
