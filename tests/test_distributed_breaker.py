"""
Distributed-safety tests: two breaker instances (standing in for two gateway
processes) share one Redis. The Lua script must keep them consistent.
"""

import threading
import time

import fakeredis
import pytest

from gateway.circuit_breaker import (
    CircuitBreakerOpenException,
    RedisCircuitBreaker,
    recent_events,
)
from gateway.schemas import CircuitState


@pytest.fixture
def server():
    return fakeredis.FakeServer()


def make_pair(server, **kwargs):
    a = RedisCircuitBreaker("openai", redis_client=fakeredis.FakeRedis(server=server), **kwargs)
    b = RedisCircuitBreaker("openai", redis_client=fakeredis.FakeRedis(server=server), **kwargs)
    return a, b


def transitions(client, provider="openai"):
    return [(e["from_state"], e["to_state"]) for e in recent_events(client, limit=200)
            if e["provider"] == provider]


def test_instances_share_state(server):
    a, b = make_pair(server, failure_threshold=2, recovery_cooldown_seconds=10)
    a.record_failure()
    b.record_failure()  # second failure seen by a different instance still counts
    assert a.get_state() == CircuitState.OPEN
    assert b.get_state() == CircuitState.OPEN
    assert b.can_execute()[0] is False


def test_concurrent_failures_trip_exactly_once(server):
    a, b = make_pair(server, failure_threshold=3, recovery_cooldown_seconds=10)
    barrier = threading.Barrier(16)

    def hammer(cb):
        barrier.wait()
        for _ in range(10):
            cb.record_failure()

    threads = [threading.Thread(target=hammer, args=(a if i % 2 else b,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    client = fakeredis.FakeRedis(server=server)
    assert transitions(client).count(("CLOSED", "OPEN")) == 1
    assert a.get_state() == CircuitState.OPEN


def test_cooldown_promotes_to_half_open_exactly_once(server):
    a, b = make_pair(server, failure_threshold=1, recovery_cooldown_seconds=0.1)
    a.record_failure()
    time.sleep(0.15)
    barrier = threading.Barrier(12)

    def read(cb):
        barrier.wait()
        cb.get_state()

    threads = [threading.Thread(target=read, args=(a if i % 2 else b,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    client = fakeredis.FakeRedis(server=server)
    assert transitions(client).count(("OPEN", "HALF_OPEN")) == 1


def test_half_open_admits_one_canary_at_a_time(server):
    a, b = make_pair(server, failure_threshold=1, recovery_cooldown_seconds=0.05,
                     half_open_success_threshold=2, half_open_max_calls=1)
    a.record_failure()
    time.sleep(0.08)

    assert a.can_execute() == (True, None)          # canary slot claimed
    assert b.can_execute() == (False, 0.0)          # slot busy, request must fail over
    with pytest.raises(CircuitBreakerOpenException) as exc:
        b.acquire()
    assert exc.value.reason == "canary_busy"

    a.record_success()                               # canary 1 passes, slot released
    assert b.get_state() == CircuitState.HALF_OPEN
    assert b.can_execute() == (True, None)
    b.record_success()                               # canary 2 passes -> healed
    assert a.get_state() == CircuitState.CLOSED


def test_canary_failure_reopens_for_everyone(server):
    a, b = make_pair(server, failure_threshold=1, recovery_cooldown_seconds=0.05)
    a.record_failure()
    time.sleep(0.08)
    assert a.can_execute()[0] is True
    a.record_failure()
    assert b.get_state() == CircuitState.OPEN
    assert b.can_execute()[0] is False


def test_stuck_canary_slot_expires(server):
    a, b = make_pair(server, failure_threshold=1, recovery_cooldown_seconds=0.05,
                     canary_lease_seconds=0.1)
    a.record_failure()
    time.sleep(0.08)
    assert a.can_execute()[0] is True   # this canary "crashes" and never reports back
    assert b.can_execute()[0] is False
    time.sleep(0.15)
    assert b.can_execute()[0] is True   # lease expired, recovery is not blocked forever


def test_success_in_closed_does_not_write_when_clean(server):
    client = fakeredis.FakeRedis(server=server)
    cb = RedisCircuitBreaker("openai", redis_client=client)
    cb.record_success()
    assert client.get("cb:openai:failures") is None


def test_events_carry_reasons(server):
    client = fakeredis.FakeRedis(server=server)
    cb = RedisCircuitBreaker("anthropic", redis_client=client, failure_threshold=1,
                             recovery_cooldown_seconds=0.05, half_open_success_threshold=1)
    cb.record_failure()
    time.sleep(0.08)
    cb.get_state()
    cb.record_success()
    reasons = [e["reason"] for e in reversed(recent_events(client)) if e["provider"] == "anthropic"]
    assert reasons == ["failure_threshold", "cooldown_elapsed", "canaries_passed"]


def test_redis_outage_falls_back_to_memory(server):
    client = fakeredis.FakeRedis(server=server)
    cb = RedisCircuitBreaker("gemini", redis_client=client, failure_threshold=2)
    server.connected = False
    cb.record_failure()
    cb.record_failure()
    assert cb.get_state() == CircuitState.OPEN
    assert cb.storage == "memory (redis unreachable)"
    server.connected = True
    assert cb.get_state() == CircuitState.CLOSED   # shared Redis state is authoritative again
    assert cb.storage == "redis"


def test_status_reports_storage_and_canaries(server):
    cb = RedisCircuitBreaker("openai", redis_client=fakeredis.FakeRedis(server=server),
                             failure_threshold=1, recovery_cooldown_seconds=0.05)
    cb.record_failure()
    status = cb.get_status()
    assert status.state == CircuitState.OPEN
    assert status.storage == "redis"
    assert 0 < status.time_until_half_open <= 0.05
    time.sleep(0.08)
    cb.can_execute()
    status = cb.get_status()
    assert status.state == CircuitState.HALF_OPEN
    assert status.half_open_inflight == 1


class SlowRedis:
    """Wraps a client and adds latency to every round trip, like a Redis across a network.

    Latency is what widens the gap between a read and a write. With it, the
    pre-Lua breaker recorded the same CLOSED -> OPEN trip twice in 5 of 5 runs.
    """

    def __init__(self, client, delay=0.02):
        self._client, self._delay = client, delay

    def __getattr__(self, name):
        attr = getattr(self._client, name)
        if not callable(attr) or name == "register_script":
            return attr

        def slow(*args, **kwargs):
            time.sleep(self._delay)
            return attr(*args, **kwargs)
        return slow

    def register_script(self, script):
        from redis.commands.core import Script
        return Script(self, script)


def make_slow_pair(server, **kwargs):
    return tuple(
        RedisCircuitBreaker("openai", redis_client=SlowRedis(fakeredis.FakeRedis(server=server)), **kwargs)
        for _ in range(2)
    )


def test_trip_recorded_once_under_network_latency(server):
    a, b = make_slow_pair(server, failure_threshold=3, recovery_cooldown_seconds=10)
    a.record_failure()
    a.record_failure()
    threads = [threading.Thread(target=cb.record_failure) for cb in (a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert transitions(fakeredis.FakeRedis(server=server)).count(("CLOSED", "OPEN")) == 1


def test_one_canary_under_network_latency(server):
    a, b = make_slow_pair(server, failure_threshold=1, recovery_cooldown_seconds=0.05)
    a.force_trip()
    time.sleep(0.08)
    admitted = []
    threads = [threading.Thread(target=lambda cb=cb: admitted.append(cb.can_execute()[0])) for cb in (a, b) * 3]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(admitted) == 1
