from __future__ import annotations
import argparse
import json
import os
import tempfile
from pathlib import Path

from .app import CleanPressureApplication
from .http_api import serve
from .release_policy import policy_block, PolicyError
from .release_ledger import ReleaseMissing
from .access_gate import StaleAccessError, AccessConflictError
from .pressure_replay import scenario_rows


def emit(payload):
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))


def load_rows(path: str):
    """Load readings from .ndjson/.json files, built-in samples, or - (stdin)."""
    if path in {"r12", "r12:partial"}:
        return scenario_rows()
    if path == "r12:complete":
        return scenario_rows(complete=True)
    if path == "-":
        import sys
        text = sys.stdin.read()
    else:
        text = Path(path).read_text()
    stripped = text.strip()
    if not stripped:
        return []
    # A complete JSON document: either an array of rows or an object wrapper.
    if stripped[0] in {"[", "{"}:
        try:
            document = json.loads(stripped)
        except json.JSONDecodeError:
            document = None
        if document is not None:
            if isinstance(document, dict) and "rows" in document:
                return document["rows"]
            if isinstance(document, list):
                return document
    # Otherwise treat the file as newline-delimited JSON (one reading/line).
    rows = []
    for line in stripped.splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def build_parser():
    parser = argparse.ArgumentParser(prog="python -m cleanpressure")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("demo")
    bench = sub.add_parser("bench")
    bench.add_argument("--items", type=int, default=2000)
    fuzz = sub.add_parser("fuzz")
    fuzz.add_argument("--iterations", type=int, default=40)

    server = sub.add_parser("serve")
    server.add_argument("--db", default="var/cleanpressure.sqlite3")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("CLEANPRESSURE_PORT", "24631")),
    )

    diagnose = sub.add_parser("diagnose", help="drift diagnosis for one batch")
    diagnose.add_argument("rows")

    plan = sub.add_parser("plan", help="build and persist a release plan")
    plan.add_argument("rows")
    plan.add_argument("--db", default="var/cleanpressure.sqlite3")
    plan.add_argument("--generation", default="v1")
    plan.add_argument(
        "--strategy",
        default=None,
        help="must equal the fixed policy; strategy is not caller-switchable",
    )

    open_cmd = sub.add_parser("open", help="execute a plan at the physical gate")
    open_cmd.add_argument("plan_id")
    open_cmd.add_argument("--db", default="var/cleanpressure.sqlite3")

    receipt = sub.add_parser("receipt", help="read a historical gate receipt")
    receipt.add_argument("plan_id")
    receipt.add_argument("--db", default="var/cleanpressure.sqlite3")

    access = sub.add_parser("access", help="list gate access records")
    access.add_argument("--db", default="var/cleanpressure.sqlite3")
    access.add_argument("--plan-id", default=None)

    authorize = sub.add_parser("authorize", help="per-zone admission check")
    authorize.add_argument("plan_id")
    authorize.add_argument("zone_id")
    authorize.add_argument("--db", default="var/cleanpressure.sqlite3")

    rule = sub.add_parser("rule", help="register or activate a rule generation")
    rule.add_argument("version")
    rule.add_argument("--db", default="var/cleanpressure.sqlite3")
    rule.add_argument("--activate", action="store_true")
    rule.add_argument("--register", action="store_true")

    sub.add_parser("policy").add_argument("--db", default="var/cleanpressure.sqlite3")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)

    if args.cmd == "bench":
        with CleanPressureApplication() as app:
            emit(app.replay_tool().bench(args.items))
        return 0
    if args.cmd == "fuzz":
        with CleanPressureApplication() as app:
            result = app.replay_tool().fuzz(args.iterations)
            emit(result.as_dict())
            return 0 if result.passed else 1
    if args.cmd == "serve":
        with CleanPressureApplication(args.db) as app:
            app.bootstrap("v1")
            serve(app, args.host, args.port)
        return 0
    if args.cmd == "demo":
        with tempfile.TemporaryDirectory(prefix="cleanpressure-") as tmp:
            db = Path(tmp) / "clean.sqlite3"
            with CleanPressureApplication(db) as app:
                emit(app.demo())
        return 0

    if args.cmd == "diagnose":
        with CleanPressureApplication() as app:
            payload = app.diagnose(load_rows(args.rows))
            emit({
                "policy": policy_block(),
                "batch_id": payload["batch_id"],
                "deltas": payload["deltas"],
                "healthy": payload["healthy"],
                "isolation": payload["isolation"],
                "missing_reference": payload["missing_reference"],
                "blocked_zones": payload["blocked_zones"],
                "problems": payload["problems"],
                "drift_invariance": app.drift_invariance(load_rows(args.rows)),
            })
        return 0

    with CleanPressureApplication(args.db) as app:
        app.bootstrap("v1")
        if args.cmd == "policy":
            emit({"active_rule": app.l.active(), **policy_block()})
        elif args.cmd == "plan":
            try:
                emit(app.prepare(
                    load_rows(args.rows), args.generation, args.strategy
                ))
            except PolicyError as exc:
                emit({"error": "strategy_not_selectable", "detail": str(exc)})
                return 2
        elif args.cmd == "open":
            try:
                emit(app.open(args.plan_id))
            except StaleAccessError as exc:
                emit({"error": "stale_generation", "detail": str(exc)})
                return 2
            except AccessConflictError as exc:
                emit({"error": "release_conflict", "detail": str(exc)})
                return 2
            except ReleaseMissing as exc:
                emit({"error": "unknown_plan", "detail": str(exc)})
                return 3
        elif args.cmd == "receipt":
            try:
                emit(app.receipt(args.plan_id))
            except ReleaseMissing as exc:
                emit({"error": "unknown_plan", "detail": str(exc)})
                return 3
        elif args.cmd == "access":
            emit({"access": app.accesses(args.plan_id), "ledger": app.l.report()})
        elif args.cmd == "authorize":
            try:
                decision = app.authorize(args.plan_id, args.zone_id)
            except StaleAccessError as exc:
                emit({
                    "plan_id": args.plan_id,
                    "zone_id": args.zone_id,
                    "allowed": False,
                    "reason": "stale_generation",
                    "detail": str(exc),
                })
                return 2
            emit(decision)
            return 0 if decision["allowed"] else 2
        elif args.cmd == "rule":
            if args.register:
                app.register_rule(args.version, args.activate)
            elif args.activate:
                app.activate_rule(args.version)
            emit({"active": app.l.active(), "history": app.l.rule_history()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
