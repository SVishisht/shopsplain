import time
import pytest
import fakeredis
from gateway.schemas import CircuitState
from gateway.circuit_breaker import RedisCircuitBreaker


@pytest.fixture
def fake_redis_client():
    """Provides an isolated fakeredis client for deterministic Redis tests."""
    server = fakeredis.FakeServer()
    return fakeredis.FakeRedis(server=server)


class TestCircuitBreakerStateTransitions:
    """
    Exhaustive unit test suite verifying all state transitions:
    - CLOSED -> CLOSED (normal flow)
    - CLOSED -> OPEN (failure threshold breached)
    - OPEN -> OPEN (cooldown still active, calls blocked)
    - OPEN -> HALF_OPEN (cooldown duration elapsed)
    - HALF_OPEN -> CLOSED (consecutive successful probes = full recovery)
    - HALF_OPEN -> OPEN (single failed probe immediately trips back to OPEN)
    Both for Redis storage and in-memory fallback.
    """

    @pytest.mark.parametrize("use_redis", [True, False])
    def test_initial_state_is_closed(self, fake_redis_client, use_redis):
        client = fake_redis_client if use_redis else None
        cb = RedisCircuitBreaker("test-provider", redis_client=client, failure_threshold=3)

        assert cb.get_state() == CircuitState.CLOSED
        can_exec, time_remaining = cb.can_execute()
        assert can_exec is True
        assert time_remaining is None

    @pytest.mark.parametrize("use_redis", [True, False])
    def test_closed_to_closed_on_success(self, fake_redis_client, use_redis):
        client = fake_redis_client if use_redis else None
        cb = RedisCircuitBreaker("test-provider", redis_client=client, failure_threshold=3)

        cb.record_success()
        cb.record_success()
        assert cb.get_state() == CircuitState.CLOSED
        assert cb.can_execute()[0] is True

    @pytest.mark.parametrize("use_redis", [True, False])
    def test_closed_stays_closed_below_threshold(self, fake_redis_client, use_redis):
        client = fake_redis_client if use_redis else None
        cb = RedisCircuitBreaker("test-provider", redis_client=client, failure_threshold=3)

        cb.record_failure()
        cb.record_failure()
        assert cb.get_state() == CircuitState.CLOSED
        assert cb.can_execute()[0] is True

        # Successful call resets failure count
        cb.record_success()
        cb.record_failure()
        assert cb.get_state() == CircuitState.CLOSED

    @pytest.mark.parametrize("use_redis", [True, False])
    def test_transition_closed_to_open_on_threshold(self, fake_redis_client, use_redis):
        """Transition 1: CLOSED -> OPEN when failures reach threshold."""
        client = fake_redis_client if use_redis else None
        cb = RedisCircuitBreaker("test-provider", redis_client=client, failure_threshold=3, recovery_cooldown_seconds=1.0)

        cb.record_failure()
        cb.record_failure()
        assert cb.get_state() == CircuitState.CLOSED

        # 3rd failure trips the breaker!
        cb.record_failure()
        assert cb.get_state() == CircuitState.OPEN

        can_exec, remaining = cb.can_execute()
        assert can_exec is False
        assert remaining is not None
        assert 0 < remaining <= 1.0

    @pytest.mark.parametrize("use_redis", [True, False])
    def test_transition_open_to_half_open_after_cooldown(self, fake_redis_client, use_redis):
        """Transition 2: OPEN -> HALF_OPEN once cooldown duration elapses."""
        client = fake_redis_client if use_redis else None
        cooldown = 0.2  # 200ms
        cb = RedisCircuitBreaker("test-provider", redis_client=client, failure_threshold=2, recovery_cooldown_seconds=cooldown)

        cb.record_failure()
        cb.record_failure()
        assert cb.get_state() == CircuitState.OPEN
        assert cb.can_execute()[0] is False

        # Wait for cooldown to pass
        time.sleep(0.25)

        # Evaluating state should transition to HALF_OPEN
        assert cb.get_state() == CircuitState.HALF_OPEN
        can_exec, remaining = cb.can_execute()
        assert can_exec is True
        assert remaining is None

    @pytest.mark.parametrize("use_redis", [True, False])
    def test_transition_half_open_to_closed_on_probe_success(self, fake_redis_client, use_redis):
        """Transition 3: HALF_OPEN -> CLOSED when canary probes succeed (Health-probe recovery)."""
        client = fake_redis_client if use_redis else None
        cb = RedisCircuitBreaker(
            "test-provider",
            redis_client=client,
            failure_threshold=2,
            recovery_cooldown_seconds=0.1,
            half_open_success_threshold=2
        )

        # Trip to OPEN
        cb.record_failure()
        cb.record_failure()
        assert cb.get_state() == CircuitState.OPEN

        # Wait for cooldown
        time.sleep(0.12)
        assert cb.get_state() == CircuitState.HALF_OPEN

        # 1st probe success
        cb.record_success()
        assert cb.get_state() == CircuitState.HALF_OPEN  # Needs 2 successes

        # 2nd probe success -> fully healed back to CLOSED!
        cb.record_success()
        assert cb.get_state() == CircuitState.CLOSED
        assert cb.can_execute()[0] is True

    @pytest.mark.parametrize("use_redis", [True, False])
    def test_transition_half_open_to_open_on_probe_failure(self, fake_redis_client, use_redis):
        """Transition 4: HALF_OPEN -> OPEN immediately if a probe fails during recovery."""
        client = fake_redis_client if use_redis else None
        cb = RedisCircuitBreaker(
            "test-provider",
            redis_client=client,
            failure_threshold=2,
            recovery_cooldown_seconds=0.1,
            half_open_success_threshold=2
        )

        # Trip to OPEN
        cb.record_failure()
        cb.record_failure()
        assert cb.get_state() == CircuitState.OPEN

        # Cooldown to HALF_OPEN
        time.sleep(0.12)
        assert cb.get_state() == CircuitState.HALF_OPEN

        # 1st probe passes
        cb.record_success()
        assert cb.get_state() == CircuitState.HALF_OPEN

        # 2nd probe FAILS -> must immediately trip back to OPEN!
        cb.record_failure()
        assert cb.get_state() == CircuitState.OPEN
        assert cb.can_execute()[0] is False

    @pytest.mark.parametrize("use_redis", [True, False])
    def test_manual_reset(self, fake_redis_client, use_redis):
        client = fake_redis_client if use_redis else None
        cb = RedisCircuitBreaker("test-provider", redis_client=client, failure_threshold=1)

        cb.record_failure()
        assert cb.get_state() == CircuitState.OPEN

        cb.reset()
        assert cb.get_state() == CircuitState.CLOSED
        assert cb.can_execute()[0] is True

    @pytest.mark.parametrize("use_redis", [True, False])
    def test_force_trip(self, fake_redis_client, use_redis):
        client = fake_redis_client if use_redis else None
        cb = RedisCircuitBreaker("test-provider", redis_client=client)

        assert cb.get_state() == CircuitState.CLOSED
        cb.force_trip()
        assert cb.get_state() == CircuitState.OPEN
        assert cb.can_execute()[0] is False
