import time
import logging
from typing import Optional, Dict, Any, Tuple
import redis
from gateway.schemas import CircuitState, CircuitBreakerStatus
from gateway.metrics import update_circuit_breaker_metric, record_transition_metric

logger = logging.getLogger("shopsplain.circuit_breaker")


class CircuitBreakerOpenException(Exception):
    """Raised when an operation is attempted while the circuit is OPEN."""
    def __init__(self, provider: str, time_remaining: float):
        self.provider = provider
        self.time_remaining = time_remaining
        super().__init__(f"Circuit breaker for provider '{provider}' is OPEN. Retry in {time_remaining:.1f}s.")


class RedisCircuitBreaker:
    """
    Redis-backed distributed Circuit Breaker with CLOSED, OPEN, HALF_OPEN states.
    Supports atomic transitions, cooldown windows, canary health-probing,
    and fallback to local in-memory storage when Redis is unavailable.
    """

    def __init__(
        self,
        provider: str,
        redis_client: Optional[redis.Redis] = None,
        failure_threshold: int = 3,
        recovery_cooldown_seconds: float = 10.0,
        half_open_success_threshold: int = 2,
        key_prefix: str = "cb:"
    ):
        self.provider = provider
        self.redis = redis_client
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = recovery_cooldown_seconds
        self.success_threshold = half_open_success_threshold
        self.prefix = f"{key_prefix}{provider}"

        # Local fallback cache if Redis is not configured or offline
        self._local_state: CircuitState = CircuitState.CLOSED
        self._local_failures: int = 0
        self._local_successes: int = 0
        self._local_last_trip: float = 0.0
        self._local_last_change: float = time.time()

        # Initialize metric
        update_circuit_breaker_metric(self.provider, self.get_state())

    def _key(self, suffix: str) -> str:
        return f"{self.prefix}:{suffix}"

    def get_state(self) -> CircuitState:
        """
        Calculates and returns the current state.
        If state is OPEN and the cooldown duration has elapsed,
        it automatically transitions to HALF_OPEN.
        """
        now = time.time()

        if self.redis:
            try:
                state_raw = self.redis.get(self._key("state"))
                current_state = CircuitState(state_raw.decode("utf-8")) if state_raw else CircuitState.CLOSED

                if current_state == CircuitState.OPEN:
                    trip_time_raw = self.redis.get(self._key("last_trip"))
                    trip_time = float(trip_time_raw) if trip_time_raw else 0.0
                    if now - trip_time >= self.cooldown_seconds:
                        # Cooldown elapsed -> transition to HALF_OPEN
                        self._transition_to(CircuitState.HALF_OPEN)
                        return CircuitState.HALF_OPEN
                return current_state
            except Exception as e:
                logger.warning(f"Redis get_state error for {self.provider}: {e}. Falling back to in-memory state.")

        # In-memory fallback
        if self._local_state == CircuitState.OPEN:
            if now - self._local_last_trip >= self.cooldown_seconds:
                self._transition_to(CircuitState.HALF_OPEN)
                return CircuitState.HALF_OPEN
        return self._local_state

    def _transition_to(self, new_state: CircuitState):
        """Internal helper to atomically change states and emit metrics."""
        old_state = self._get_current_raw_state()
        if old_state == new_state:
            return

        now = time.time()
        logger.info(f"[{self.provider}] Circuit Breaker transition: {old_state.value} -> {new_state.value}")

        if self.redis:
            try:
                pipe = self.redis.pipeline()
                pipe.set(self._key("state"), new_state.value)
                pipe.set(self._key("last_state_change"), str(now))
                if new_state == CircuitState.OPEN:
                    pipe.set(self._key("last_trip"), str(now))
                    pipe.set(self._key("successes"), 0)
                elif new_state == CircuitState.HALF_OPEN:
                    pipe.set(self._key("successes"), 0)
                elif new_state == CircuitState.CLOSED:
                    pipe.set(self._key("failures"), 0)
                    pipe.set(self._key("successes"), 0)
                pipe.execute()
            except Exception as e:
                logger.warning(f"Redis error during transition for {self.provider}: {e}")

        # Sync local memory
        self._local_state = new_state
        self._local_last_change = now
        if new_state == CircuitState.OPEN:
            self._local_last_trip = now
            self._local_successes = 0
        elif new_state == CircuitState.HALF_OPEN:
            self._local_successes = 0
        elif new_state == CircuitState.CLOSED:
            self._local_failures = 0
            self._local_successes = 0

        # Emit metrics
        record_transition_metric(self.provider, old_state, new_state)

    def _get_current_raw_state(self) -> CircuitState:
        if self.redis:
            try:
                state_raw = self.redis.get(self._key("state"))
                if state_raw:
                    return CircuitState(state_raw.decode("utf-8"))
            except Exception:
                pass
        return self._local_state

    def can_execute(self) -> Tuple[bool, Optional[float]]:
        """
        Checks if a request is permitted.
        Returns:
            (True, None) if request is allowed.
            (False, time_remaining) if circuit is OPEN and request should be blocked.
        """
        current_state = self.get_state()

        if current_state == CircuitState.CLOSED:
            return True, None

        if current_state == CircuitState.HALF_OPEN:
            # Canary/probe request allowed
            return True, None

        # State is OPEN
        now = time.time()
        trip_time = self._get_last_trip_time()
        remaining = max(0.0, self.cooldown_seconds - (now - trip_time))
        return False, remaining

    def _get_last_trip_time(self) -> float:
        if self.redis:
            try:
                trip_time_raw = self.redis.get(self._key("last_trip"))
                if trip_time_raw:
                    return float(trip_time_raw)
            except Exception:
                pass
        return self._local_last_trip

    def record_success(self):
        """Called upon successful request completion."""
        current_state = self.get_state()

        if current_state == CircuitState.HALF_OPEN:
            successes = self._increment_counter("successes")
            logger.info(f"[{self.provider}] Health probe success ({successes}/{self.success_threshold})")
            if successes >= self.success_threshold:
                # Fully healed! Transition to CLOSED
                logger.info(f"[{self.provider}] Health probe threshold satisfied. Circuit HEALED -> CLOSED.")
                self._transition_to(CircuitState.CLOSED)
        elif current_state == CircuitState.CLOSED:
            # Reset failure count if any transient errors occurred earlier
            self._reset_counter("failures")

    def record_failure(self):
        """Called upon error/timeout/exception."""
        current_state = self.get_state()

        if current_state == CircuitState.HALF_OPEN:
            # In HALF_OPEN, even a single failure immediately trips back to OPEN
            logger.warning(f"[{self.provider}] Health probe failed in HALF_OPEN. Tripping back to OPEN.")
            self._transition_to(CircuitState.OPEN)
        elif current_state == CircuitState.CLOSED:
            failures = self._increment_counter("failures")
            logger.warning(f"[{self.provider}] Request failed ({failures}/{self.failure_threshold})")
            if failures >= self.failure_threshold:
                logger.error(f"[{self.provider}] Failure threshold reached! Tripping circuit to OPEN.")
                self._transition_to(CircuitState.OPEN)

    def force_trip(self):
        """Chaos testing: force circuit to OPEN."""
        self._transition_to(CircuitState.OPEN)

    def reset(self):
        """Manually reset circuit breaker to CLOSED and clear counters."""
        self._transition_to(CircuitState.CLOSED)
        self._reset_counter("failures")
        self._reset_counter("successes")

    def _increment_counter(self, counter_name: str) -> int:
        if self.redis:
            try:
                return int(self.redis.incr(self._key(counter_name)))
            except Exception as e:
                logger.warning(f"Redis incr error: {e}")

        if counter_name == "failures":
            self._local_failures += 1
            return self._local_failures
        else:
            self._local_successes += 1
            return self._local_successes

    def _reset_counter(self, counter_name: str):
        if self.redis:
            try:
                self.redis.set(self._key(counter_name), 0)
                return
            except Exception:
                pass

        if counter_name == "failures":
            self._local_failures = 0
        else:
            self._local_successes = 0

    def get_status(self) -> CircuitBreakerStatus:
        """Returns structured status representation."""
        state = self.get_state()
        failures = self._get_counter("failures")
        successes = self._get_counter("successes")
        last_trip = self._get_last_trip_time()

        now = time.time()
        time_until_half_open = None
        if state == CircuitState.OPEN:
            time_until_half_open = max(0.0, self.cooldown_seconds - (now - last_trip))

        return CircuitBreakerStatus(
            provider=self.provider,
            state=state,
            failure_count=failures,
            success_count=successes,
            threshold=self.failure_threshold,
            cooldown_seconds=self.cooldown_seconds,
            time_until_half_open=time_until_half_open,
            last_failure_time=last_trip if last_trip > 0 else None,
            last_state_change=self._local_last_change
        )

    def _get_counter(self, counter_name: str) -> int:
        if self.redis:
            try:
                val = self.redis.get(self._key(counter_name))
                if val:
                    return int(val)
            except Exception:
                pass
        return self._local_failures if counter_name == "failures" else self._local_successes
