from __future__ import annotations
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .release_ledger import ReleaseMissing, StaleRelease, ReleaseConflict
from .access_gate import StaleAccessError, AccessConflictError, AccessError
from .release_policy import PolicyError, RELEASE_STRATEGY, policy_block

OPEN = re.compile(r"^/api/releases/([^/]+)/open$")
RECEIPT = re.compile(r"^/api/releases/([^/]+)/receipt$")
AUTHORIZE = re.compile(r"^/api/releases/([^/]+)/authorize/([^/]+)$")
RULES = re.compile(r"^/api/rules/([^/]+)/(activate|register)$")


def routes():
    return [
        {"method": "GET", "path": "/healthz"},
        {"method": "GET", "path": "/routes"},
        {"method": "GET", "path": "/api/policy"},
        {"method": "POST", "path": "/api/pressure/diagnose"},
        {"method": "POST", "path": "/api/pressure/plan"},
        {"method": "POST", "path": "/api/releases/{id}/open"},
        {"method": "GET", "path": "/api/releases/{id}/receipt"},
        {"method": "POST", "path": "/api/releases/{id}/authorize/{zone}"},
        {"method": "GET", "path": "/api/access?plan_id="},
        {"method": "GET", "path": "/api/ledger"},
        {"method": "POST", "path": "/api/rules/{version}/register"},
        {"method": "POST", "path": "/api/rules/{version}/activate"},
    ]


def handler(app):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def out(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def body(self):
            length = int(self.headers.get("Content-Length", "0"))
            if not length:
                return {}
            return json.loads(self.rfile.read(length))

        def do_GET(self):
            path = self.path.split("?")[0]
            query = self.path.split("?", 1)[1] if "?" in self.path else ""
            if path == "/healthz":
                self.out(200, {"status": "ok", "strategy": RELEASE_STRATEGY})
            elif path == "/routes":
                self.out(200, {"routes": routes()})
            elif path == "/api/policy":
                self.out(200, {
                    "active_rule": app.bootstrap(),
                    **policy_block(),
                })
            elif path == "/api/access":
                plan_id = None
                for part in query.split("&"):
                    if part.startswith("plan_id="):
                        plan_id = part.split("=", 1)[1] or None
                self.out(200, {"access": app.accesses(plan_id)})
            elif path == "/api/ledger":
                self.out(200, app.l.report())
            else:
                match = RECEIPT.match(path)
                if match:
                    try:
                        self.out(200, app.receipt(match.group(1)))
                    except ReleaseMissing as exc:
                        self.out(404, {"error": "unknown_plan", "detail": str(exc)})
                    return
                self.out(404, {"error": "not_found"})

        def do_POST(self):
            try:
                data = self.body()
                if self.path == "/api/pressure/diagnose":
                    payload = app.diagnose(data["rows"])
                    self.out(200, {
                        "policy": policy_block(),
                        "batch_id": payload["batch_id"],
                        "deltas": payload["deltas"],
                        "healthy": payload["healthy"],
                        "isolation": payload["isolation"],
                        "missing_reference": payload["missing_reference"],
                        "blocked_zones": payload["blocked_zones"],
                        "problems": payload["problems"],
                    })
                    return
                if self.path == "/api/pressure/plan":
                    # strategy field, if present, must equal the fixed policy;
                    # callers cannot switch strategies through this endpoint.
                    result = app.prepare(
                        data["rows"],
                        data.get("generation", "v1"),
                        data.get("strategy"),
                        tuple(data.get("applied", [])) if data.get("applied") is not None else None,
                    )
                    self.out(201, result)
                    return
                match = OPEN.match(self.path)
                if match:
                    self.out(200, app.open(match.group(1)))
                    return
                match = AUTHORIZE.match(self.path)
                if match:
                    decision = app.authorize(match.group(1), match.group(2))
                    self.out(200 if decision["allowed"] else 403, decision)
                    return
                match = RULES.match(self.path)
                if match:
                    version, action = match.groups()
                    if action == "register":
                        app.register_rule(version, bool(data.get("activate", False)))
                    else:
                        app.activate_rule(version)
                    self.out(200, {"active": app.l.active(), "history": app.l.rule_history()})
                    return
                self.out(404, {"error": "not_found"})
            except PolicyError as exc:
                self.out(400, {"error": "strategy_not_selectable", "detail": str(exc)})
            except ReleaseMissing as exc:
                self.out(404, {"error": "unknown_plan", "detail": str(exc)})
            except (StaleRelease, StaleAccessError) as exc:
                self.out(409, {"error": "stale_generation", "detail": str(exc)})
            except (ReleaseConflict, AccessConflictError) as exc:
                self.out(409, {"error": "release_conflict", "detail": str(exc)})
            except (KeyError, ValueError, json.JSONDecodeError) as exc:
                self.out(400, {"error": "bad_request", "detail": str(exc)})
            except AccessError as exc:
                self.out(409, {"error": "access_rejected", "detail": str(exc)})
            except Exception as exc:  # pragma: no cover - defensive
                self.out(409, {"error": type(exc).__name__, "detail": str(exc)})

    return H


def build_server(app, host="127.0.0.1", port=24631):
    return ThreadingHTTPServer((host, port), handler(app))


def serve(app, host, port):
    server = build_server(app, host, port)
    print(json.dumps({
        "listening": f"http://{host}:{port}",
        "strategy": RELEASE_STRATEGY,
        "routes": routes(),
    }))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
