import logging
import time
from typing import Any, Dict, List, Optional

import redis

from gateway.budget import DailyQuota
from gateway.chaos import chaos_engine
from gateway.circuit_breaker import CircuitBreakerOpenException, RedisCircuitBreaker
from gateway.config import settings
from gateway.metrics import (
    ACTIVE_INFLIGHT_REQUESTS,
    LLM_REQUEST_DURATION_SECONDS,
    LLM_REQUESTS_TOTAL,
    record_failover_metric,
)
from gateway.providers import ProviderAdapter
from gateway.schemas import CircuitState

logger = logging.getLogger("shopsplain.router")


class AllProvidersFailed(RuntimeError):
    pass


class SelfHealingRouter:
    """
    Rule-based multi-provider router.

    For each request it walks the task's provider chain and uses the first provider
    whose circuit breaker admits the call. Failures are recorded against that
    provider's breaker and the request moves on to the next provider, so callers see
    one answer, plus a history of what was skipped and why.
    """

    def __init__(self, redis_client: Optional[redis.Redis] = None):
        self.redis = redis_client
        self.quota = DailyQuota(redis_client, settings.daily_request_limits,
                                paid=settings.paid_providers, require_shared=settings.use_redis)
        self.circuit_breakers: Dict[str, RedisCircuitBreaker] = {}
        for chain in settings.routing_chains.values():
            for provider in chain:
                self.get_circuit_breaker(provider)

    def get_circuit_breaker(self, provider: str) -> RedisCircuitBreaker:
        if provider not in self.circuit_breakers:
            self.circuit_breakers[provider] = RedisCircuitBreaker(
                provider=provider,
                redis_client=self.redis,
                failure_threshold=settings.cb_failure_threshold,
                recovery_cooldown_seconds=settings.cb_cooldown_seconds,
                half_open_success_threshold=settings.cb_success_threshold,
                half_open_max_calls=settings.cb_half_open_max_calls,
                canary_lease_seconds=settings.cb_canary_lease_seconds,
            )
        return self.circuit_breakers[provider]

    def get_route_chain(self, task: str) -> List[str]:
        return settings.routing_chains.get(task, settings.routing_chains.get("default", ["openai", "mock"]))

    def breaker_states(self) -> Dict[str, str]:
        return {p: cb.get_state().value for p, cb in self.circuit_breakers.items()}

    async def execute_request(
        self,
        task: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 1500,
        response_format: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        chain = self.get_route_chain(task)
        failover_history: List[str] = []
        last_error: Optional[Exception] = None

        ACTIVE_INFLIGHT_REQUESTS.inc()
        try:
            for i, provider in enumerate(chain):
                next_provider = chain[i + 1] if i + 1 < len(chain) else "exhausted"

                if not ProviderAdapter.is_available(provider):
                    failover_history.append(f"Provider '{provider}' has no API key configured. Skipping.")
                    record_failover_metric(provider, next_provider, reason="not_configured")
                    continue

                live = ProviderAdapter.is_live(provider)
                if live and not self.quota.has_room(provider):
                    failover_history.append(self._quota_message(provider, "daily_limit"))
                    record_failover_metric(provider, next_provider, reason="daily_limit")
                    continue

                cb = self.get_circuit_breaker(provider)
                try:
                    cb.acquire()
                except CircuitBreakerOpenException as blocked:
                    if blocked.reason == "canary_busy":
                        msg = (f"Provider '{provider}' is recovering (HALF_OPEN) and its canary slot "
                               f"is taken. Skipping.")
                    else:
                        msg = (f"Provider '{provider}' circuit is OPEN "
                               f"(cooldown: {blocked.time_remaining:.1f}s remaining). Skipping.")
                    logger.warning(msg)
                    failover_history.append(msg)
                    record_failover_metric(provider, next_provider,
                                           reason="circuit_open" if blocked.reason == "open" else blocked.reason)
                    continue

                if live:
                    # Reserve the call atomically: the check above is only a cheap pre-filter.
                    allowed, why = self.quota.try_acquire(provider)
                    if not allowed:
                        logger.warning("Skipping '%s': %s", provider, why)
                        failover_history.append(self._quota_message(provider, why))
                        record_failover_metric(provider, next_provider, reason=why)
                        continue

                start = time.perf_counter()
                try:
                    await chaos_engine.evaluate_and_apply(provider)
                    result = await ProviderAdapter.call_provider(
                        provider=provider,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        response_format=response_format,
                    )
                except Exception as e:
                    latency = time.perf_counter() - start
                    last_error = e
                    logger.error("Provider '%s' failed after %.2fs: %s", provider, latency, e)
                    cb.record_failure()
                    LLM_REQUESTS_TOTAL.labels(
                        provider=provider,
                        model=settings.provider_models.get(provider, "unknown"),
                        status="error",
                        route=task,
                    ).inc()
                    record_failover_metric(provider, next_provider, reason=type(e).__name__)
                    # Provider error text stays in the server log: it can echo request
                    # details or key fragments, so clients only see the error type.
                    detail = f": {str(e)[:80]}" if not live else ""
                    failover_history.append(
                        f"Provider '{provider}' failed with {type(e).__name__}{detail}. "
                        f"Failing over to '{next_provider}'."
                    )
                    continue

                latency = time.perf_counter() - start
                cb.record_success()
                model = result.get("model", "unknown")
                LLM_REQUESTS_TOTAL.labels(provider=provider, model=model, status="success", route=task).inc()
                LLM_REQUEST_DURATION_SECONDS.labels(provider=provider, model=model).observe(latency)

                return {
                    "content": result["content"],
                    "provider_used": provider,
                    "model_used": model,
                    "simulated": bool(result.get("simulated", False)),
                    "latency_ms": round(latency * 1000, 2),
                    "failover_occurred": len(failover_history) > 0,
                    "failover_history": failover_history,
                    "circuit_breaker_states": self.breaker_states(),
                }

            if last_error is not None:
                logger.error("All providers in chain %s exhausted. Last error: %s", chain, last_error)
            raise AllProvidersFailed(
                f"All providers in chain {chain} are unavailable right now. "
                f"Last error: {type(last_error).__name__ if last_error else 'none'}")
        finally:
            ACTIVE_INFLIGHT_REQUESTS.dec()

    def _quota_message(self, provider: str, reason: str) -> str:
        if reason == "no_cap":
            return (f"Provider '{provider}' is paid and has no daily cap set "
                    f"(DAILY_REQUEST_LIMITS). Skipping.")
        if reason == "counter_unavailable":
            return (f"Provider '{provider}' is paid and its usage counter (Redis) is "
                    f"unreachable. Skipping until it is back.")
        kind = "spending" if provider in self.quota.paid else "free-tier"
        return (f"Provider '{provider}' reached its daily {kind} cap "
                f"({self.quota.limit(provider)} calls). Skipping until tomorrow (UTC).")

    async def probe_provider_health(self, provider: str) -> Dict[str, Any]:
        """Operator-triggered health probe; its result counts toward the breaker."""
        cb = self.get_circuit_breaker(provider)
        before = cb.get_state()
        start = time.perf_counter()
        try:
            await chaos_engine.evaluate_and_apply(provider)
            if ProviderAdapter.is_live(provider):
                allowed, why = self.quota.try_acquire(provider)
                if not allowed:
                    return {"provider": provider, "probe_result": "skipped", "reason": why,
                            "latency_ms": 0.0, "state_before": before.value,
                            "state_after": before.value, "healed": False}
            ok = await ProviderAdapter.health_probe(provider)
        except Exception as e:
            logger.warning("Health probe for '%s' hit chaos fault: %s", provider, e)
            ok = False
        latency = time.perf_counter() - start

        after = cb.record_success() if ok else cb.record_failure()
        return {
            "provider": provider,
            "probe_result": "success" if ok else "failed",
            "latency_ms": round(latency * 1000, 2),
            "state_before": before.value,
            "state_after": after.value,
            "healed": ok and after == CircuitState.CLOSED,
        }
