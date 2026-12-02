#!/usr/bin/env bash
# End-to-end check of a running ShopSplain stack.
#   docker compose up -d --build && ./scripts/smoke_test.sh
# Optional: BASE=http://localhost:8000 PROM=http://localhost:9090 ./scripts/smoke_test.sh
set -euo pipefail
BASE="${BASE:-http://localhost:8000}"
PROM="${PROM:-http://localhost:9090}"
pass() { printf '  \033[32mok\033[0m  %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$1"; exit 1; }
json() { python3 -c "import sys,json; d=json.load(sys.stdin); print($1)"; }
# Set ADMIN_TOKEN when the gateway has one, so operator actions are allowed.
post() { curl -fsS -X POST "$BASE$1" -H 'Content-Type: application/json' ${ADMIN_TOKEN:+-H "X-Admin-Token: $ADMIN_TOKEN"} ${2:+-d "$2"}; }

echo "Waiting for gateway at $BASE"
for i in $(seq 1 60); do curl -fsS "$BASE/health" >/dev/null 2>&1 && break; sleep 2; [ "$i" = 60 ] && fail "gateway never became healthy"; done

[ "$(curl -fsS "$BASE/health" | json 'd["redis_connected"]')" = "True" ] && pass "gateway healthy and connected to Redis" || fail "gateway is not connected to Redis"
for page in / /dashboard /demo-store /static/shopsplain.css /docs; do
  curl -fsS -o /dev/null "$BASE$page" && pass "GET $page" || fail "GET $page"
done

CHAOS=$(curl -fsS "$BASE/health" | json 'd.get("chaos_enabled", True)')
if [ "$CHAOS" = "True" ]; then post /api/chaos/clear >/dev/null; post /api/circuit-breaker/reset >/dev/null; fi
PRODUCT='{"title":"Smoke test kettle","price":30,"original_price":40,"rating":4.4,"review_count":900}'
[ "$(post /api/analyze-product "$PRODUCT" | json 'd["verdict"] in ("Strong Buy","Consider","Caution","Do Not Buy")')" = "True" ] \
  && pass "analyze-product returns a verdict" || fail "analyze-product"

if [ "$CHAOS" = "True" ]; then
post /api/chaos/inject '{"provider":"openai","fault_type":"error","error_code":500}' >/dev/null
for i in 1 2 3; do used=$(post /api/analyze-product "$PRODUCT" | json 'd["provider_used"]'); done
[ "$used" != "openai" ] && pass "failover: answered by $used while openai fails" || fail "no failover"
[ "$(curl -fsS "$BASE/api/providers/status" | json 'd["circuit_breakers"]["openai"]["state"]')" = "OPEN" ] \
  && pass "openai breaker tripped to OPEN" || fail "breaker did not trip"
[ "$(curl -fsS "$BASE/api/providers/status" | json 'd["circuit_breakers"]["openai"]["storage"]')" = "redis" ] \
  && pass "breaker state stored in Redis" || fail "breaker not using Redis"

post /api/chaos/clear >/dev/null
sleep 6
post "/api/health-probe?provider=openai" >/dev/null
state=$(post "/api/health-probe?provider=openai" | json 'd["state_after"]')
[ "$state" = "CLOSED" ] && pass "openai healed via canary probes" || fail "openai did not heal (state $state)"
[ "$(curl -fsS "$BASE/api/events?limit=3" | json '",".join(e["to_state"] for e in d)')" = "CLOSED,HALF_OPEN,OPEN" ] \
  && pass "event stream recorded OPEN -> HALF_OPEN -> CLOSED" || fail "event stream order unexpected"

else
  echo "  skip failover and healing checks (chaos is off on this gateway)"
fi

if [ "$CHAOS" = "True" ]; then
  curl -fsS "$BASE/metrics" | grep -q 'circuit_breaker_transitions_total{from_state="CLOSED",provider="openai",to_state="OPEN"}' \
    && pass "transition metric exported" || fail "metric missing"
else
  curl -fsS "$BASE/metrics" | grep -q 'circuit_breaker_state' && pass "metrics exported" || fail "metrics missing"
  [ "$(curl -fsS "$BASE/api/providers/status" | json 'd["circuit_breakers"]["mock"]["storage"]')" = "redis" ] \
    && pass "breaker state stored in Redis" || fail "breaker not using Redis (check REDIS_URL)"
fi

if curl -fsS "$PROM/-/ready" >/dev/null 2>&1; then
  for i in $(seq 1 15); do
    health=$(curl -fsS "$PROM/api/v1/targets" | json '[t["health"] for t in d["data"]["activeTargets"] if t["labels"]["job"]=="shopsplain-gateway"][0]' 2>/dev/null || true)
    [ "$health" = "up" ] && break; sleep 2
  done
  [ "$health" = "up" ] && pass "Prometheus is scraping the gateway" || fail "Prometheus target not up ($health)"
else
  echo "  skip Prometheus not reachable at $PROM"
fi
echo "All checks passed."
