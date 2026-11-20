import pytest
import fakeredis
from gateway.router import SelfHealingRouter
from gateway.chaos import chaos_engine
from gateway.schemas import ChaosFaultConfig, CircuitState


@pytest.fixture
def test_router():
    server = fakeredis.FakeServer()
    client = fakeredis.FakeRedis(server=server)
    router = SelfHealingRouter(redis_client=client)
    chaos_engine.clear_faults()
    yield router
    chaos_engine.clear_faults()


@pytest.mark.asyncio
async def test_chaos_rate_limit_injection_causes_failover(test_router):
    """
    Simulate a 429 Rate Limit on the primary provider.
    The gateway catches the chaos error, trips the breaker, and fails over to secondary.
    """
    chain = test_router.get_route_chain("product_analysis")
    primary = chain[0]

    # Inject 429 rate limit fault on primary
    fault = ChaosFaultConfig(
        provider=primary,
        fault_type="rate_limit",
        probability=1.0
    )
    chaos_engine.inject_fault(fault)

    assert len(chaos_engine.get_active_faults()) == 1

    messages = [{"role": "user", "content": "Analyze product"}]
    result = await test_router.execute_request(
        task="product_analysis",
        messages=messages
    )

    # Failover must have caught the rate limit and succeeded on next provider
    assert result["failover_occurred"] is True
    assert result["provider_used"] != primary
    assert any("Rate limit exceeded" in h for h in result["failover_history"])


@pytest.mark.asyncio
async def test_chaos_server_error_trips_circuit_breaker(test_router):
    """
    Repeated 500 server errors simulated via chaos engine
    trips the primary provider's circuit breaker to OPEN.
    """
    chain = test_router.get_route_chain("product_analysis")
    primary = chain[0]
    cb = test_router.get_circuit_breaker(primary)

    # Inject 500 error fault
    fault = ChaosFaultConfig(
        provider=primary,
        fault_type="error",
        error_code=500,
        probability=1.0
    )
    chaos_engine.inject_fault(fault)

    messages = [{"role": "user", "content": "Analyze product"}]

    # Run requests up to failure threshold (3)
    for _ in range(3):
        res = await test_router.execute_request(task="product_analysis", messages=messages)
        assert res["failover_occurred"] is True

    # Primary circuit breaker should now be tripped to OPEN!
    assert cb.get_state() == CircuitState.OPEN


@pytest.mark.asyncio
async def test_clearing_chaos_restores_provider(test_router):
    """Clearing chaos removes faults and allows healthy traffic."""
    fault = ChaosFaultConfig(
        provider="all",
        fault_type="error",
        error_code=503,
        probability=1.0
    )
    chaos_engine.inject_fault(fault)
    assert len(chaos_engine.get_active_faults()) == 1

    chaos_engine.clear_faults()
    assert len(chaos_engine.get_active_faults()) == 0
