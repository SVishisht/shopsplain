import pytest
import fakeredis
from unittest.mock import patch, AsyncMock
from gateway.router import SelfHealingRouter
from gateway.schemas import CircuitState


@pytest.fixture
def test_router():
    server = fakeredis.FakeServer()
    client = fakeredis.FakeRedis(server=server)
    router = SelfHealingRouter(redis_client=client)
    return router


@pytest.mark.asyncio
async def test_rule_based_routing_selection(test_router):
    """Verifies that route chains are resolved based on task rules."""
    analysis_chain = test_router.get_route_chain("product_analysis")
    assert "openai" in analysis_chain
    assert "mock" in analysis_chain

    chat_chain = test_router.get_route_chain("chat")
    assert "chat" in test_router.get_route_chain("chat") or len(chat_chain) > 1

    default_chain = test_router.get_route_chain("unknown_task")
    assert len(default_chain) > 0


@pytest.mark.asyncio
async def test_successful_request_no_failover(test_router):
    """Tests normal execution when primary provider responds cleanly."""
    messages = [{"role": "user", "content": "Analyze product"}]

    result = await test_router.execute_request(
        task="product_analysis",
        messages=messages
    )

    assert result["failover_occurred"] is False
    assert len(result["failover_history"]) == 0
    assert "content" in result
    assert result["latency_ms"] >= 0


@pytest.mark.asyncio
async def test_automatic_failover_when_primary_circuit_open(test_router):
    """
    Tests automatic transparent failover when primary provider's circuit breaker is OPEN.
    Primary is skipped immediately and request routes to secondary.
    """
    chain = test_router.get_route_chain("product_analysis")
    primary = chain[0]
    secondary = chain[1]

    # Force trip the primary provider's circuit
    primary_cb = test_router.get_circuit_breaker(primary)
    primary_cb.force_trip()
    assert primary_cb.get_state() == CircuitState.OPEN

    messages = [{"role": "user", "content": "Analyze product"}]
    result = await test_router.execute_request(
        task="product_analysis",
        messages=messages
    )

    # Failover should have occurred
    assert result["failover_occurred"] is True
    assert len(result["failover_history"]) >= 1
    assert any(f"'{primary}' circuit is OPEN" in h for h in result["failover_history"])
    assert result["provider_used"] != primary


@pytest.mark.asyncio
async def test_automatic_failover_on_provider_runtime_error(test_router):
    """
    Tests automatic failover when primary provider encounters an unexpected API error
    or rate limit during execution.
    """
    chain = test_router.get_route_chain("product_analysis")
    primary = chain[0]

    messages = [{"role": "user", "content": "Analyze product"}]

    # Patch ProviderAdapter.call_provider to fail only when called for primary provider
    from gateway.providers import ProviderAdapter
    original_call = ProviderAdapter.call_provider

    async def mock_call(provider, *args, **kwargs):
        if provider == primary:
            raise ConnectionError("Simulated 503 Provider Gateway Timeout")
        return await original_call(provider, *args, **kwargs)

    with patch.object(ProviderAdapter, "call_provider", side_effect=mock_call):
        result = await test_router.execute_request(
            task="product_analysis",
            messages=messages
        )

        assert result["failover_occurred"] is True
        assert any(f"Provider '{primary}' failed" in h for h in result["failover_history"])
        assert result["provider_used"] != primary


@pytest.mark.asyncio
async def test_active_health_probe_recovery(test_router):
    """Tests the router's active health probe to heal a HALF_OPEN provider."""
    provider = "openai"
    cb = test_router.get_circuit_breaker(provider)

    # Force trip to OPEN
    cb.force_trip()
    assert cb.get_state() == CircuitState.OPEN

    # Set cooldown to 0 and trigger state update to HALF_OPEN
    cb.cooldown_seconds = 0.0
    assert cb.get_state() == CircuitState.HALF_OPEN

    # Probe 1: probe success
    probe1 = await test_router.probe_provider_health(provider)
    assert probe1["probe_result"] == "success"

    # Probe 2: probe success -> reaches success threshold (2) -> HEALED
    probe2 = await test_router.probe_provider_health(provider)
    assert probe2["probe_result"] == "success"
    assert probe2["healed"] is True
    assert cb.get_state() == CircuitState.CLOSED
