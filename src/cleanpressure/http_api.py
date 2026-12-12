from __future__ import annotations
import json,re
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from .app import CleanPressureApplication
OPEN=re.compile(r"^/api/releases/([^/]+)/open$")
def routes():return [{"method":"GET","path":"/healthz"},{"method":"GET","path":"/routes"},
    {"method":"POST","path":"/api/pressure/plan"},{"method":"POST","path":"/api/releases/{id}/open"},
    {"method":"GET","path":"/api/access?plan_id="}]
def handler(app):
    class H(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def out(self,s,p):
            b=json.dumps(p,ensure_ascii=False).encode();self.send_response(s);self.send_header("Content-Length",str(len(b)));self.send_header("Content-Type","application/json");self.end_headers();self.wfile.write(b)
        def body(self):n=int(self.headers.get("Content-Length","0"));return json.loads(self.rfile.read(n))
        def do_GET(self):
            p=self.path.split("?")[0]
            if p=="/healthz":self.out(200,{"status":"ok"})
            elif p=="/routes":self.out(200,{"routes":routes()})
            elif p=="/api/access":self.out(200,{"access":[x.as_dict() for x in app.l.accesses()]})
            else:self.out(404,{"error":"not_found"})
        def do_POST(self):
            try:
                d=self.body()
                if self.path=="/api/pressure/plan":self.out(201,app.prepare(d["rows"],d.get("generation","v1"),d.get("strategy","zone_scoped"),tuple(d.get("applied",[]))));return
                m=OPEN.match(self.path)
                if m:self.out(200,app.open(m.group(1)));return
                self.out(404,{"error":"not_found"})
            except Exception as e:self.out(409,{"error":str(e)})
    return H
def build_server(app,host="127.0.0.1",port=24631):return ThreadingHTTPServer((host,port),handler(app))
def serve(app,host,port):
    s=build_server(app,host,port);print(json.dumps({"listening":f"http://{host}:{port}","routes":routes()}))
    try:s.serve_forever()
    except KeyboardInterrupt:pass
    finally:s.server_close()
