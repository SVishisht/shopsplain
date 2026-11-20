import time
import logging
from typing import Dict, List, Any, Optional, Tuple
import redis

from gateway.config import settings
from gateway.schemas import RouteRuleTask, CircuitState
from gateway.circuit_breaker import RedisCircuitBreaker, CircuitBreakerOpenException
from gateway.providers import ProviderAdapter
from gateway.chaos import chaos_engine
from gateway.metrics import (
    LLM_REQUESTS_TOTAL,
    LLM_REQUEST_DURATION_SECONDS,
    record_failover_metric,
    ACTIVE_INFLIGHT_REQUESTS
)

logger = logging.getLogger("shopsplain.router")


class SelfHealingRouter:
    """
    Intelligent Rule-Based Multi-Provider Gateway Router with:
    - Task-based provider chain routing
    - Redis-backed circuit breakers per provider
    - Automatic transparent failover
    - Health-probe recovery execution
    - Prometheus latency and request accounting
    """

    def __init__(self, redis_client: Optional[redis.Redis] = None):
        self.redis = redis_client
        self.circuit_breakers: Dict[str, RedisCircuitBreaker] = {}
        
        # Initialize circuit breakers for all configured providers
        all_providers = set()
        for chain in settings.routing_chains.values():
            all_providers.update(chain)
        for provider in all_providers:
            self.circuit_breakers[provider] = RedisCircuitBreaker(
                provider=provider,
                redis_client=self.redis,
                failure_threshold=settings.cb_failure_threshold,
                recovery_cooldown_seconds=settings.cb_cooldown_seconds,
                half_open_success_threshold=settings.cb_success_threshold
            )

    def get_circuit_breaker(self, provider: str) -> RedisCircuitBreaker:
        if provider not in self.circuit_breakers:
            self.circuit_breakers[provider] = RedisCircuitBreaker(
                provider=provider,
                redis_client=self.redis,
                failure_threshold=settings.cb_failure_threshold,
                recovery_cooldown_seconds=settings.cb_cooldown_seconds,
                half_open_success_threshold=settings.cb_success_threshold
            )
        return self.circuit_breakers[provider]

    def get_route_chain(self, task: str) -> List[str]:
        return settings.routing_chains.get(task, settings.routing_chains.get("default", ["openai", "mock"]))

    async def execute_request(
        self,
        task: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 1500,
        response_format: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Executes an LLM request using rule-based routing with automatic circuit-breaker failover.
        """
        chain = self.get_route_chain(task)
        failover_history: List[str] = []
        last_error = None

        ACTIVE_INFLIGHT_REQUESTS.inc()
        try:
            for i, provider in enumerate(chain):
                cb = self.get_circuit_breaker(provider)
                can_exec, time_remaining = cb.can_execute()

                if not can_exec:
                    # Circuit is OPEN! Automatically fail over to the next candidate
                    msg = f"Provider '{provider}' circuit is OPEN (cooldown: {time_remaining:.1f}s remaining). Skipping."
                    logger.warning(msg)
                    failover_history.append(msg)
                    
                    next_provider = chain[i + 1] if i + 1 < len(chain) else "none"
                    record_failover_metric(provider, next_provider, reason="circuit_open")
                    continue

                # Provider circuit is CLOSED or HALF_OPEN
                start_time = time.time()
                try:
                    # 1. Apply any injected chaos faults (synthetic latency, rate-limiting, error)
                    await chaos_engine.evaluate_and_apply(provider)

                    # 2. Execute inference call
                    result = await ProviderAdapter.call_provider(
                        provider=provider,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        response_format=response_format
                    )
                    latency = time.time() - start_time

                    # 3. Successful execution: record success in circuit breaker
                    cb.record_success()

                    # 4. Metrics recording
                    LLM_REQUESTS_TOTAL.labels(
                        provider=provider,
                        model=result.get("model", "unknown"),
                        status="success",
                        route=task
                    ).inc()
                    LLM_REQUEST_DURATION_SECONDS.labels(
                        provider=provider,
                        model=result.get("model", "unknown")
                    ).observe(latency)

                    # Return complete payload with execution telemetry
                    return {
                        "content": result["content"],
                        "provider_used": provider,
                        "model_used": result.get("model", "unknown"),
                        "latency_ms": round(latency * 1000, 2),
                        "failover_occurred": len(failover_history) > 0,
                        "failover_history": failover_history,
                        "circuit_breaker_states": {
                            p: self.get_circuit_breaker(p).get_state().value
                            for p in self.circuit_breakers
                        }
                    }

                except Exception as e:
                    latency = time.time() - start_time
                    last_error = e
                    logger.error(f"Provider '{provider}' execution failed after {latency:.2f}s: {e}")

                    # Trip/update circuit breaker state
                    cb.record_failure()

                    # Record metric
                    LLM_REQUESTS_TOTAL.labels(
                        provider=provider,
                        model=settings.provider_models.get(provider, "unknown"),
                        status="error",
                        route=task
                    ).inc()

                    # Failover notice
                    next_provider = chain[i + 1] if i + 1 < len(chain) else "exhausted"
                    record_failover_metric(provider, next_provider, reason=type(e).__name__)
                    failover_history.append(f"Provider '{provider}' failed with {type(e).__name__}: {str(e)[:80]}. Failing over to '{next_provider}'.")

            # If all providers in chain failed:
            raise RuntimeError(f"All providers in chain {chain} exhausted. Last error: {last_error}")

        finally:
            ACTIVE_INFLIGHT_REQUESTS.dec()

    async def probe_provider_health(self, provider: str) -> Dict[str, Any]:
        """
        Active health probe execution for recovering HALF_OPEN circuit breakers.
        """
        cb = self.get_circuit_breaker(provider)
        current_state = cb.get_state()

        logger.info(f"Triggering health probe for '{provider}' (current state: {current_state.value})")
        probe_start = time.time()
        success = await ProviderAdapter.health_probe(provider)
        latency = time.time() - probe_start

        if success:
            cb.record_success()
            new_state = cb.get_state()
            return {
                "provider": provider,
                "probe_result": "success",
                "latency_ms": round(latency * 1000, 2),
                "state_before": current_state.value,
                "state_after": new_state.value,
                "healed": new_state == CircuitState.CLOSED
            }
        else:
            cb.record_failure()
            new_state = cb.get_state()
            return {
                "provider": provider,
                "probe_result": "failed",
                "latency_ms": round(latency * 1000, 2),
                "state_before": current_state.value,
                "state_after": new_state.value,
                "healed": False
            }
