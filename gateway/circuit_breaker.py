"""
Distributed circuit breaker for LLM providers.

Every state change runs inside a single Redis Lua script, so the read-decide-write
step is atomic across any number of gateway instances sharing one Redis. Time comes
from Redis (`TIME`), not from each instance's clock, so instances with skewed clocks
still agree on when a cooldown has elapsed.

States:
    CLOSED     traffic flows; consecutive failures are counted
    OPEN       traffic is rejected; the router fails over to the next provider
    HALF_OPEN  a limited number of canary requests may pass to test recovery

Redis keys (per provider, prefix `cb:<provider>:`):
    state, failures, successes, last_trip, last_state_change, canary
plus a shared stream `cb:events` holding the most recent state transitions.

When Redis is not configured, or a Redis call fails, the breaker falls back to an
in-process state machine with identical rules guarded by a lock.
"""

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Tuple

import redis

from gateway.metrics import record_transition_metric, update_circuit_breaker_metric
from gateway.schemas import CircuitBreakerStatus, CircuitState

logger = logging.getLogger("shopsplain.circuit_breaker")

EVENTS_MAXLEN = 200

# One script, several operations. KEYS and ARGV layout is documented in _run_redis().
_BREAKER_LUA = r"""
local K_STATE, K_FAIL, K_SUCC, K_TRIP, K_CHANGE, K_CANARY, K_EVENTS =
  KEYS[1], KEYS[2], KEYS[3], KEYS[4], KEYS[5], KEYS[6], KEYS[7]
local cooldown     = tonumber(ARGV[1])
local fail_thr     = tonumber(ARGV[2])
local succ_thr     = tonumber(ARGV[3])
local canary_max   = tonumber(ARGV[4])
local canary_lease = tonumber(ARGV[5])
local provider     = ARGV[6]
local maxlen       = ARGV[7]
local op           = ARGV[8]

local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local transitions = {}

local function num(key)
  return tonumber(redis.call('GET', key) or '0') or 0
end

local function state()
  return redis.call('GET', K_STATE) or 'CLOSED'
end

local function move(old, new, reason)
  if old == new then return end
  redis.call('SET', K_STATE, new)
  redis.call('SET', K_CHANGE, string.format('%.6f', now))
  redis.call('SET', K_SUCC, 0)
  redis.call('DEL', K_CANARY)
  if new == 'OPEN' then
    redis.call('SET', K_TRIP, string.format('%.6f', now))
  elseif new == 'CLOSED' then
    redis.call('SET', K_FAIL, 0)
  end
  redis.call('XADD', K_EVENTS, 'MAXLEN', '~', maxlen, '*',
    'provider', provider, 'from', old, 'to', new, 'reason', reason,
    'ts', string.format('%.6f', now))
  transitions[#transitions + 1] = old .. '>' .. new .. '>' .. reason
end

-- Lazily promote OPEN -> HALF_OPEN once the cooldown has elapsed.
local function refresh()
  local s = state()
  if s == 'OPEN' and now - num(K_TRIP) >= cooldown then
    move('OPEN', 'HALF_OPEN', 'cooldown_elapsed')
    return 'HALF_OPEN'
  end
  return s
end

local s = refresh()
local allowed = 0
local remaining = 0
local verdict = ''

if op == 'acquire' then
  if s == 'CLOSED' then
    allowed = 1
    verdict = 'closed'
  elseif s == 'OPEN' then
    remaining = math.max(0, cooldown - (now - num(K_TRIP)))
    verdict = 'open'
  else
    local inflight = redis.call('INCR', K_CANARY)
    if inflight <= canary_max then
      redis.call('PEXPIRE', K_CANARY, canary_lease)
      allowed = 1
      verdict = 'canary'
    else
      redis.call('DECR', K_CANARY)
      verdict = 'canary_busy'
    end
  end

elseif op == 'success' then
  if s == 'HALF_OPEN' then
    if num(K_CANARY) > 0 then redis.call('DECR', K_CANARY) end
    local succ = redis.call('INCR', K_SUCC)
    if succ >= succ_thr then
      move('HALF_OPEN', 'CLOSED', 'canaries_passed')
      s = 'CLOSED'
    end
  elseif s == 'CLOSED' then
    -- Only write when there is something to clear: no Redis write per healthy request.
    if num(K_FAIL) ~= 0 then redis.call('SET', K_FAIL, 0) end
  end

elseif op == 'failure' then
  if s == 'CLOSED' then
    local fails = redis.call('INCR', K_FAIL)
    if fails >= fail_thr then
      move('CLOSED', 'OPEN', 'failure_threshold')
      s = 'OPEN'
    end
  elseif s == 'HALF_OPEN' then
    move('HALF_OPEN', 'OPEN', 'canary_failed')
    s = 'OPEN'
  end

elseif op == 'force_open' then
  if s == 'OPEN' then
    redis.call('SET', K_TRIP, string.format('%.6f', now))
  else
    move(s, 'OPEN', 'forced')
    s = 'OPEN'
  end

elseif op == 'reset' then
  move(s, 'CLOSED', 'manual_reset')
  s = 'CLOSED'
  redis.call('SET', K_FAIL, 0)
  redis.call('SET', K_SUCC, 0)
  redis.call('DEL', K_CANARY)
end

if s == 'OPEN' and remaining == 0 then
  remaining = math.max(0, cooldown - (now - num(K_TRIP)))
end

return {
  s,
  table.concat(transitions, ','),
  allowed,
  string.format('%.6f', remaining),
  verdict,
  num(K_FAIL),
  num(K_SUCC),
  num(K_CANARY),
  redis.call('GET', K_TRIP) or '0',
  redis.call('GET', K_CHANGE) or '0'
}
"""


class CircuitBreakerOpenException(Exception):
    """Raised when a provider may not be called right now.

    `reason` is "open" while the breaker is cooling down, or "canary_busy" when the
    breaker is HALF_OPEN and every canary slot is already taken.
    """

    def __init__(self, provider: str, time_remaining: float, reason: str = "open"):
        self.provider = provider
        self.time_remaining = time_remaining
        self.reason = reason
        if reason == "canary_busy":
            message = (
                f"Circuit breaker for provider '{provider}' is HALF_OPEN and its canary "
                f"slots are busy."
            )
        else:
            message = (
                f"Circuit breaker for provider '{provider}' is OPEN. "
                f"Retry in {time_remaining:.1f}s."
            )
        super().__init__(message)


@dataclass
class BreakerSnapshot:
    """Result of one breaker operation."""

    state: CircuitState
    allowed: bool
    remaining: float
    verdict: str
    failures: int
    successes: int
    canary_inflight: int
    last_trip: float
    last_state_change: float
    transitions: List[Tuple[CircuitState, CircuitState, str]]


# Shared in-process event log, used when Redis is unavailable.
_LOCAL_EVENTS: Deque[Dict[str, object]] = deque(maxlen=EVENTS_MAXLEN)
_LOCAL_EVENTS_LOCK = threading.Lock()


def recent_events(redis_client: Optional[redis.Redis], limit: int = 50,
                  key_prefix: str = "cb:") -> List[Dict[str, object]]:
    """Most recent breaker transitions, newest first, from Redis or local memory."""
    if redis_client is not None:
        try:
            rows = redis_client.xrevrange(f"{key_prefix}events", count=limit)
            events = []
            for entry_id, fields in rows:
                decoded = {k.decode(): v.decode() for k, v in fields.items()}
                events.append({
                    "id": entry_id.decode(),
                    "provider": decoded.get("provider"),
                    "from_state": decoded.get("from"),
                    "to_state": decoded.get("to"),
                    "reason": decoded.get("reason"),
                    "ts": float(decoded.get("ts", 0)),
                })
            return events
        except Exception as exc:  # pragma: no cover - depends on Redis outage
            logger.warning("Could not read breaker events from Redis: %s", exc)
    with _LOCAL_EVENTS_LOCK:
        return list(reversed(_LOCAL_EVENTS))[:limit]


class RedisCircuitBreaker:
    """Redis-backed distributed circuit breaker with an in-memory fallback."""

    def __init__(
        self,
        provider: str,
        redis_client: Optional[redis.Redis] = None,
        failure_threshold: int = 3,
        recovery_cooldown_seconds: float = 5.0,
        half_open_success_threshold: int = 2,
        half_open_max_calls: int = 1,
        canary_lease_seconds: float = 30.0,
        key_prefix: str = "cb:",
    ):
        self.provider = provider
        self.redis = redis_client
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = recovery_cooldown_seconds
        self.success_threshold = half_open_success_threshold
        self.half_open_max_calls = max(1, half_open_max_calls)
        self.canary_lease_seconds = canary_lease_seconds
        self.key_prefix = key_prefix
        self.prefix = f"{key_prefix}{provider}"

        self._script = self.redis.register_script(_BREAKER_LUA) if self.redis is not None else None
        self._degraded = False

        # In-memory fallback state
        self._lock = threading.Lock()
        self._local_state: CircuitState = CircuitState.CLOSED
        self._local_failures = 0
        self._local_successes = 0
        self._local_canary = 0
        self._local_canary_expires = 0.0
        self._local_last_trip = 0.0
        self._local_last_change = time.time()

        update_circuit_breaker_metric(self.provider, self.get_state())

    # ------------------------------------------------------------------ public API

    @property
    def storage(self) -> str:
        if self.redis is None:
            return "memory"
        return "memory (redis unreachable)" if self._degraded else "redis"

    def get_state(self) -> CircuitState:
        """Current state. Promotes OPEN -> HALF_OPEN once the cooldown has elapsed."""
        return self._run("state").state

    def can_execute(self) -> Tuple[bool, Optional[float]]:
        """Ask permission to send one request.

        Returns (True, None) when allowed. In HALF_OPEN this claims a canary slot,
        which is released by the next record_success() / record_failure().
        Returns (False, seconds_remaining) when blocked; seconds_remaining is 0.0
        when the breaker is HALF_OPEN with all canary slots taken.
        """
        snap = self._run("acquire")
        if snap.allowed:
            return True, None
        return False, snap.remaining

    def acquire(self) -> BreakerSnapshot:
        """Like can_execute() but raises CircuitBreakerOpenException when blocked."""
        snap = self._run("acquire")
        if not snap.allowed:
            raise CircuitBreakerOpenException(self.provider, snap.remaining, snap.verdict)
        return snap

    def record_success(self) -> CircuitState:
        snap = self._run("success")
        if snap.transitions and snap.state == CircuitState.CLOSED:
            logger.info("[%s] canaries passed, circuit HEALED -> CLOSED", self.provider)
        return snap.state

    def record_failure(self) -> CircuitState:
        snap = self._run("failure")
        if snap.state != CircuitState.OPEN:
            logger.warning("[%s] request failed (%d/%d)", self.provider,
                           snap.failures, self.failure_threshold)
        return snap.state

    def force_trip(self) -> None:
        """Operator / chaos override: open the circuit now."""
        self._run("force_open")

    def reset(self) -> None:
        """Operator override: close the circuit and clear all counters."""
        self._run("reset")

    def get_status(self) -> CircuitBreakerStatus:
        snap = self._run("state")
        return CircuitBreakerStatus(
            provider=self.provider,
            state=snap.state,
            failure_count=snap.failures,
            success_count=snap.successes,
            threshold=self.failure_threshold,
            cooldown_seconds=self.cooldown_seconds,
            success_threshold=self.success_threshold,
            half_open_inflight=snap.canary_inflight,
            half_open_max_calls=self.half_open_max_calls,
            time_until_half_open=snap.remaining if snap.state == CircuitState.OPEN else None,
            last_failure_time=snap.last_trip or None,
            last_state_change=snap.last_state_change or None,
            storage=self.storage,
        )

    # ------------------------------------------------------------------ internals

    def _run(self, op: str) -> BreakerSnapshot:
        snap: Optional[BreakerSnapshot] = None
        if self._script is not None:
            try:
                snap = self._run_redis(op)
                if self._degraded:
                    logger.info("[%s] Redis reachable again; using shared state", self.provider)
                    self._degraded = False
            except redis.RedisError as exc:
                if not self._degraded:
                    logger.warning("[%s] Redis error (%s); falling back to in-memory breaker",
                                   self.provider, exc)
                self._degraded = True
        if snap is None:
            snap = self._run_local(op)

        for old, new, reason in snap.transitions:
            logger.info("[%s] circuit %s -> %s (%s)", self.provider, old.value, new.value, reason)
            record_transition_metric(self.provider, old, new)
        update_circuit_breaker_metric(self.provider, snap.state)
        return snap

    def _key(self, suffix: str) -> str:
        return f"{self.prefix}:{suffix}"

    def _run_redis(self, op: str) -> BreakerSnapshot:
        keys = [
            self._key("state"),
            self._key("failures"),
            self._key("successes"),
            self._key("last_trip"),
            self._key("last_state_change"),
            self._key("canary"),
            f"{self.key_prefix}events",
        ]
        args = [
            self.cooldown_seconds,
            self.failure_threshold,
            self.success_threshold,
            self.half_open_max_calls,
            int(self.canary_lease_seconds * 1000),
            self.provider,
            EVENTS_MAXLEN,
            op,
        ]
        raw = self._script(keys=keys, args=args)

        def text(value) -> str:
            return value.decode() if isinstance(value, bytes) else str(value)

        transitions = []
        for item in filter(None, text(raw[1]).split(",")):
            old, new, reason = item.split(">")
            transitions.append((CircuitState(old), CircuitState(new), reason))

        return BreakerSnapshot(
            state=CircuitState(text(raw[0])),
            allowed=int(raw[2]) == 1,
            remaining=float(text(raw[3])),
            verdict=text(raw[4]),
            failures=int(raw[5]),
            successes=int(raw[6]),
            canary_inflight=int(raw[7]),
            last_trip=float(text(raw[8])),
            last_state_change=float(text(raw[9])),
            transitions=transitions,
        )

    def _run_local(self, op: str) -> BreakerSnapshot:
        """In-memory twin of the Lua script. Same rules, guarded by a lock."""
        with self._lock:
            now = time.time()
            transitions: List[Tuple[CircuitState, CircuitState, str]] = []

            def move(new: CircuitState, reason: str) -> None:
                old = self._local_state
                if old == new:
                    return
                self._local_state = new
                self._local_last_change = now
                self._local_successes = 0
                self._local_canary = 0
                if new == CircuitState.OPEN:
                    self._local_last_trip = now
                elif new == CircuitState.CLOSED:
                    self._local_failures = 0
                transitions.append((old, new, reason))
                with _LOCAL_EVENTS_LOCK:
                    _LOCAL_EVENTS.append({
                        "id": f"local-{now:.6f}",
                        "provider": self.provider,
                        "from_state": old.value,
                        "to_state": new.value,
                        "reason": reason,
                        "ts": now,
                    })

            if self._local_canary and now >= self._local_canary_expires:
                self._local_canary = 0  # canary lease expired
            if (self._local_state == CircuitState.OPEN
                    and now - self._local_last_trip >= self.cooldown_seconds):
                move(CircuitState.HALF_OPEN, "cooldown_elapsed")

            state = self._local_state
            allowed = False
            remaining = 0.0
            verdict = ""

            if op == "acquire":
                if state == CircuitState.CLOSED:
                    allowed, verdict = True, "closed"
                elif state == CircuitState.OPEN:
                    verdict = "open"
                elif self._local_canary < self.half_open_max_calls:
                    self._local_canary += 1
                    self._local_canary_expires = now + self.canary_lease_seconds
                    allowed, verdict = True, "canary"
                else:
                    verdict = "canary_busy"

            elif op == "success":
                if state == CircuitState.HALF_OPEN:
                    self._local_canary = max(0, self._local_canary - 1)
                    self._local_successes += 1
                    if self._local_successes >= self.success_threshold:
                        move(CircuitState.CLOSED, "canaries_passed")
                elif state == CircuitState.CLOSED:
                    self._local_failures = 0

            elif op == "failure":
                if state == CircuitState.CLOSED:
                    self._local_failures += 1
                    if self._local_failures >= self.failure_threshold:
                        move(CircuitState.OPEN, "failure_threshold")
                elif state == CircuitState.HALF_OPEN:
                    move(CircuitState.OPEN, "canary_failed")

            elif op == "force_open":
                if state == CircuitState.OPEN:
                    self._local_last_trip = now
                else:
                    move(CircuitState.OPEN, "forced")

            elif op == "reset":
                move(CircuitState.CLOSED, "manual_reset")
                self._local_failures = 0
                self._local_successes = 0
                self._local_canary = 0

            state = self._local_state
            if state == CircuitState.OPEN:
                remaining = max(0.0, self.cooldown_seconds - (now - self._local_last_trip))

            return BreakerSnapshot(
                state=state,
                allowed=allowed,
                remaining=remaining,
                verdict=verdict,
                failures=self._local_failures,
                successes=self._local_successes,
                canary_inflight=self._local_canary,
                last_trip=self._local_last_trip,
                last_state_change=self._local_last_change,
                transitions=transitions,
            )
