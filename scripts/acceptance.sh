#!/usr/bin/env bash
# Reproducible joint acceptance for CleanPressure.
#
# Obligation A (drift diagnosis): same paired readings give identical
# corrected deltas, health and isolation under common offset/gain, reorder,
# re-send and micro-batch slicing. Missing/conflict/sub-floor zones cannot
# masquerade as compliant.
#
# Obligation B (gate execution): the fixed zone_scoped policy releases A/B/C
# and holds D; re-sending a plan returns the original receipt; sealed, wrong
# and stale-rule plans cannot gain admission; receipts survive restart and
# rule rollback.
#
# Usage: scripts/acceptance.sh [cli|http]   (default: cli)
set -euo pipefail

MODE="${1:-cli}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
export PYTHONPATH="$ROOT/src"
WORK="$(mktemp -d)"
DB="$WORK/accept.sqlite3"
trap 'rm -rf "$WORK"; jobs -pr | xargs -r kill 2>/dev/null || true' EXIT
CP="python3 -m cleanpressure"
fail() { echo "ASSERT FAILED: $*" >&2; exit 1; }

# ---------------------------------------------------------------------------
# Obligation A - drift diagnosis (CLI, shared by both modes)
# ---------------------------------------------------------------------------
echo "== A. drift diagnosis invariants =="
$CP diagnose r12 > "$WORK/diag.json"
jq -e '.healthy == ["A","B","C"]
  and (.isolation.sealed == ["D"])
  and (.isolation.reasons.D == ["missing_reference"])
  and (.deltas | map(select(.zone_id=="A")) | .[0].corrected == "12")
  and (.deltas | map(select(.zone_id=="D")) | .[0].corrected == null)' "$WORK/diag.json" >/dev/null \
  || fail "partial diagnosis"
jq -e '.drift_invariance.offset_invariant == true
  and .drift_invariance.gain_decision_invariant == true
  and .drift_invariance.order_invariant == true
  and .drift_invariance.resend_invariant == true' "$WORK/diag.json" >/dev/null \
  || fail "drift invariance flags"
$CP diagnose r12:complete > "$WORK/diag-complete.json"
jq -e '.isolation.ready == ["A","B","C","D"] and .isolation.complete == true' \
  "$WORK/diag-complete.json" >/dev/null || fail "D completion diagnosis"
$CP fuzz --iterations 40 | jq -e '.passed == true' >/dev/null || fail "fuzz"
echo "   A passed: offset/gain/order/resend/slicing invariants, missing D held"

# ---------------------------------------------------------------------------
# Obligation B - fixed policy + physical gate
# ---------------------------------------------------------------------------
if [ "$MODE" = "cli" ]; then
  echo "== B. fixed-policy gate workflow over CLI =="
  $CP policy --db "$DB" | jq -e '.strategy == "zone_scoped" and .selectable == false' >/dev/null \
    || fail "policy not pinned"

  # Caller cannot switch strategy through a request field.
  if $CP plan r12 --db "$DB" --strategy suite >"$WORK/switch.json" 2>/dev/null; then
    fail "suite strategy was selectable"
  fi
  jq -e '.error == "strategy_not_selectable"' "$WORK/switch.json" >/dev/null \
    || fail "switch refusal shape"

  # Partial batch: A/B/C released, D sealed.
  $CP plan r12 --db "$DB" > "$WORK/plan1.json"
  PID1="$(jq -r '.plan.plan_id' "$WORK/plan1.json")"
  jq -e '[.plan.actions[].zone_id] == ["A","B","C"]
    and .plan.sealed_zones == ["D"]
    and .plan.strategy == "zone_scoped"
    and .plan.generation == "v1"' "$WORK/plan1.json" >/dev/null || fail "partial plan"

  $CP open "$PID1" --db "$DB" > "$WORK/open1.json"
  jq -e '.receipt.zones == ["A","B","C"] and .receipt.replayed == false' "$WORK/open1.json" >/dev/null \
    || fail "first open"
  # Re-send the same plan: same receipt, no extra door records.
  $CP open "$PID1" --db "$DB" > "$WORK/open1b.json"
  jq -e '.receipt.replayed == true and .receipt.zones == ["A","B","C"]' "$WORK/open1b.json" >/dev/null \
    || fail "idempotent replay"
  $CP access --db "$DB" | jq -e '(.access | length) == 3' >/dev/null || fail "duplicate door record"

  # Sealed zone and wrong zone cannot gain admission (CLI exits 2 on denial).
  $CP authorize "$PID1" D --db "$DB" > "$WORK/auth-d.json" || true
  jq -e '.allowed == false and .reason == "sealed_zone"' "$WORK/auth-d.json" >/dev/null \
    || fail "sealed D admitted"
  $CP authorize "$PID1" E --db "$DB" > "$WORK/auth-e.json" || true
  jq -e '.allowed == false and .reason == "zone_not_released"' "$WORK/auth-e.json" >/dev/null \
    || fail "wrong zone admitted"

  # D supplies its reference: only D is appended; A/B/C receipt untouched.
  $CP plan r12:complete --db "$DB" > "$WORK/plan2.json"
  PID2="$(jq -r '.plan.plan_id' "$WORK/plan2.json")"
  jq -e '[.plan.actions[].zone_id] == ["D"] and .plan.state == "incremental"' "$WORK/plan2.json" >/dev/null \
    || fail "incremental plan"
  [ "$PID1" != "$PID2" ] || fail "plan ids collided"
  $CP open "$PID2" --db "$DB" | jq -e '.receipt.zones == ["D"]' >/dev/null || fail "D open"
  $CP receipt "$PID1" --db "$DB" | jq -e '.zones == ["A","B","C"]' >/dev/null || fail "A/B/C receipt mutated"

  # Restart: a brand-new process against the same SQLite file reads everything.
  $CP receipt "$PID2" --db "$DB" | jq -e '.zones == ["D"] and .strategy == "zone_scoped"' >/dev/null \
    || fail "restart readback"
  $CP open "$PID1" --db "$DB" | jq -e '.receipt.replayed == true' >/dev/null || fail "restart replay"
  $CP access --db "$DB" | jq -e '(.access | length) == 4' >/dev/null || fail "restart duplicated records"

  # Rule rollback: old-generation plan rejected, historical receipt retained.
  $CP rule v2 --register --activate --db "$DB" | jq -e '.active == "v2"' >/dev/null
  if $CP open "$PID1" --db "$DB" >"$WORK/stale.json" 2>/dev/null; then fail "stale plan opened"; fi
  jq -e '.error == "stale_generation"' "$WORK/stale.json" >/dev/null || fail "stale rejection shape"
  $CP receipt "$PID1" --db "$DB" | jq -e '.zones == ["A","B","C"] and .generation == "v1"' >/dev/null \
    || fail "history lost after rollback"
  echo "   B passed (CLI): release, idempotency, sealed/wrong/stale refusal, restart, history"

# ---------------------------------------------------------------------------
# HTTP mode
# ---------------------------------------------------------------------------
else
  echo "== B. fixed-policy gate workflow over HTTP =="
  PORT=24731
  BASE="http://127.0.0.1:$PORT"
  $CP serve --db "$DB" --port "$PORT" >"$WORK/server.log" 2>&1 &
  for _ in $(seq 1 50); do curl -sf "$BASE/healthz" >/dev/null && break; sleep 0.1; done

  curl -sf "$BASE/api/policy" | jq -e '.strategy == "zone_scoped" and .selectable == false' >/dev/null \
    || fail "http policy"
  python3 -c 'import json;from cleanpressure.pressure_replay import scenario_rows;json.dump({"rows":scenario_rows()},open("'"$WORK"'/partial.json","w"))'

  code="$(curl -s -o "$WORK/switch.json" -w '%{http_code}' -X POST "$BASE/api/pressure/plan" \
    -H 'Content-Type: application/json' -d "$(jq '. + {strategy:"suite"}' "$WORK/partial.json")")"
  [ "$code" = "400" ] || fail "http switch status $code"
  jq -e '.error == "strategy_not_selectable"' "$WORK/switch.json" >/dev/null || fail "http switch body"

  code="$(curl -s -o "$WORK/plan1.json" -w '%{http_code}' -X POST "$BASE/api/pressure/plan" \
    -H 'Content-Type: application/json' -d @"$WORK/partial.json")"
  [ "$code" = "201" ] || fail "http plan status"
  PID1="$(jq -r '.plan.plan_id' "$WORK/plan1.json")"
  jq -e '[.plan.actions[].zone_id] == ["A","B","C"] and .plan.sealed_zones == ["D"]' "$WORK/plan1.json" >/dev/null

  curl -sf -X POST "$BASE/api/releases/$PID1/open" | jq -e '.receipt.replayed == false' >/dev/null
  curl -sf -X POST "$BASE/api/releases/$PID1/open" | jq -e '.receipt.replayed == true' >/dev/null
  curl -sf "$BASE/api/access?plan_id=$PID1" | jq -e '(.access|length) == 3' >/dev/null
  [ "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE/api/releases/$PID1/authorize/D")" = "403" ] \
    || fail "http sealed admission"

  python3 -c 'import json;from cleanpressure.pressure_replay import scenario_rows;json.dump({"rows":scenario_rows(complete=True)},open("'"$WORK"'/complete.json","w"))'
  curl -sf -X POST "$BASE/api/pressure/plan" -H 'Content-Type: application/json' \
    -d @"$WORK/complete.json" > "$WORK/plan2.json"
  PID2="$(jq -r '.plan.plan_id' "$WORK/plan2.json")"
  jq -e '[.plan.actions[].zone_id] == ["D"]' "$WORK/plan2.json" >/dev/null
  curl -sf -X POST "$BASE/api/releases/$PID2/open" | jq -e '.receipt.zones == ["D"]' >/dev/null

  # Restart the server process against the same database file.
  jobs -pr | xargs -r kill; wait 2>/dev/null || true
  $CP serve --db "$DB" --port "$PORT" >>"$WORK/server.log" 2>&1 &
  for _ in $(seq 1 50); do curl -sf "$BASE/healthz" >/dev/null && break; sleep 0.1; done
  curl -sf "$BASE/api/releases/$PID1/receipt" | jq -e '.zones == ["A","B","C"]' >/dev/null
  curl -sf -X POST "$BASE/api/releases/$PID1/open" | jq -e '.receipt.replayed == true' >/dev/null
  curl -sf "$BASE/api/ledger" | jq -e '.access.records == 4' >/dev/null

  # Rollback rule generation and confirm old plans are refused, history kept.
  curl -sf -X POST "$BASE/api/rules/v2/register" -H 'Content-Type: application/json' -d '{"activate":true}' >/dev/null
  [ "$(curl -s -o "$WORK/stale.json" -w '%{http_code}' -X POST "$BASE/api/releases/$PID1/open")" = "409" ] \
    || fail "http stale status"
  jq -e '.error == "stale_generation"' "$WORK/stale.json" >/dev/null
  curl -sf "$BASE/api/releases/$PID1/receipt" | jq -e '.zones == ["A","B","C"] and .generation == "v1"' >/dev/null
  echo "   B passed (HTTP): release, idempotency, sealed/stale refusal, restart, history"
fi

echo "ALL ACCEPTANCE CHECKS PASSED ($MODE)"
