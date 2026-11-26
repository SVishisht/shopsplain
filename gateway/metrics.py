from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST
from gateway.schemas import CircuitState

# Prometheus Metrics Definitions
LLM_REQUESTS_TOTAL = Counter(
    "llm_requests_total",
    "Total number of LLM inference requests processed by gateway",
    ["provider", "model", "status", "route"]
)

LLM_REQUEST_DURATION_SECONDS = Histogram(
    "llm_request_duration_seconds",
    "Latency of LLM requests handled by provider",
    ["provider", "model"],
    buckets=[0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
)

CIRCUIT_BREAKER_STATE = Gauge(
    "circuit_breaker_state",
    "Current state of circuit breaker per provider (0=CLOSED, 1=HALF_OPEN, 2=OPEN)",
    ["provider"]
)

CIRCUIT_BREAKER_TRANSITIONS_TOTAL = Counter(
    "circuit_breaker_transitions_total",
    "Total state transitions experienced by circuit breaker",
    ["provider", "from_state", "to_state"]
)

FAILOVER_EVENTS_TOTAL = Counter(
    "failover_events_total",
    "Total provider failover executions triggered",
    ["from_provider", "to_provider", "reason"]
)

CACHE_LOOKUPS_TOTAL = Counter(
    "answer_cache_lookups_total",
    "Answer cache lookups by route and result (hit or miss)",
    ["route", "result"]
)

ACTIVE_INFLIGHT_REQUESTS = Gauge(
    "active_inflight_requests",
    "Current active inflight requests being processed by gateway"
)

STATE_VALUE_MAP = {
    CircuitState.CLOSED: 0,
    CircuitState.HALF_OPEN: 1,
    CircuitState.OPEN: 2
}


def update_circuit_breaker_metric(provider: str, state: CircuitState):
    val = STATE_VALUE_MAP.get(state, 0)
    CIRCUIT_BREAKER_STATE.labels(provider=provider).set(val)


def record_transition_metric(provider: str, from_state: CircuitState, to_state: CircuitState):
    CIRCUIT_BREAKER_TRANSITIONS_TOTAL.labels(
        provider=provider,
        from_state=from_state.value,
        to_state=to_state.value
    ).inc()
    update_circuit_breaker_metric(provider, to_state)


def record_failover_metric(from_provider: str, to_provider: str, reason: str = "breaker_open"):
    FAILOVER_EVENTS_TOTAL.labels(
        from_provider=from_provider,
        to_provider=to_provider,
        reason=reason
    ).inc()


def get_latest_metrics() -> bytes:
    return generate_latest()
