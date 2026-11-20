import logging
from contextlib import asynccontextmanager
from typing import Optional, Dict, Any
import redis
from fastapi import FastAPI, HTTPException, Response, Query
from fastapi.middleware.cors import CORSMiddleware

from gateway.config import settings
from gateway.schemas import (
    ProductData,
    ProductAnalysisResponse,
    ChatRequest,
    ChatResponse,
    ChaosFaultConfig,
    GatewayStatusResponse
)
from gateway.router import SelfHealingRouter
from gateway.shopping_service import ShoppingAssistantService
from gateway.chaos import chaos_engine
from gateway.metrics import get_latest_metrics, CONTENT_TYPE_LATEST

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("shopsplain.main")

# State globals
redis_client: Optional[redis.Redis] = None
router: Optional[SelfHealingRouter] = None
shopping_service: Optional[ShoppingAssistantService] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client, router, shopping_service
    logger.info("Initializing ShopSplain Gateway...")

    if settings.use_redis:
        try:
            r = redis.from_url(settings.redis_url, socket_timeout=2.0)
            r.ping()
            redis_client = r
            logger.info(f"Connected to Redis at {settings.redis_url}")
        except Exception as e:
            logger.warning(f"Could not connect to Redis ({e}). Running in-memory circuit breakers.")
            redis_client = None
    else:
        logger.info("USE_REDIS is false. Using in-memory circuit breakers.")
        redis_client = None

    router = SelfHealingRouter(redis_client=redis_client)
    shopping_service = ShoppingAssistantService(router=router)
    yield
    logger.info("Shutting down ShopSplain Gateway...")


from fastapi.responses import HTMLResponse
from gateway.dashboard import get_dashboard_html

app = FastAPI(
    title="ShopSplain AI Shopping Gateway",
    description="Self-Healing Multi-Provider LLM Gateway with Redis Circuit Breaker & Chaos Testing",
    version="1.0.0",
    lifespan=lifespan
)

@app.get("/", response_class=HTMLResponse)
@app.get("/dashboard", response_class=HTMLResponse)
async def serve_dashboard():
    """Serves the interactive ShopSplain web dashboard."""
    return HTMLResponse(content=get_dashboard_html())

# Enable CORS for Chrome Extension and local web dashboards
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check():
    redis_alive = False
    if redis_client:
        try:
            redis_alive = bool(redis_client.ping())
        except Exception:
            redis_alive = False
    return {
        "status": "healthy",
        "service": "ShopSplain Gateway",
        "redis_connected": redis_alive
    }


@app.get("/metrics")
def prometheus_metrics():
    """Prometheus scrape endpoint."""
    return Response(content=get_latest_metrics(), media_type=CONTENT_TYPE_LATEST)


@app.post("/api/analyze-product", response_model=ProductAnalysisResponse)
async def analyze_product(product: ProductData):
    """
    Main Shopping Assistant endpoint:
    Performs full product review analysis, fake review detection, price sanity check,
    and buy verdict via self-healing multi-provider gateway.
    """
    if not shopping_service:
        raise HTTPException(status_code=503, detail="Gateway not fully initialized")
    try:
        return await shopping_service.analyze_product(product)
    except Exception as e:
        logger.error(f"Error analyzing product: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest):
    """
    Interactive shopping assistant conversation endpoint.
    """
    if not shopping_service:
        raise HTTPException(status_code=503, detail="Gateway not fully initialized")
    try:
        return await shopping_service.chat_about_product(
            messages=request.messages,
            product=request.product_context
        )
    except Exception as e:
        logger.error(f"Error in chat endpoint: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/providers/status", response_model=GatewayStatusResponse)
async def get_gateway_status():
    """
    Returns live status of all providers, circuit breaker state machine,
    active routes, and injected chaos configurations.
    """
    if not router:
        raise HTTPException(status_code=503, detail="Gateway not ready")

    cb_statuses = {
        name: cb.get_status()
        for name, cb in router.circuit_breakers.items()
    }
    return GatewayStatusResponse(
        gateway_version="1.0.0",
        circuit_breakers=cb_statuses,
        active_routing_rules=settings.routing_chains,
        chaos_active=len(chaos_engine.get_active_faults()) > 0,
        active_faults=chaos_engine.get_active_faults()
    )


@app.post("/api/circuit-breaker/reset")
async def reset_circuit_breaker(provider: Optional[str] = Query(None, description="Specific provider or all")):
    """
    Manually resets circuit breaker state to CLOSED.
    """
    if not router:
        raise HTTPException(status_code=503, detail="Gateway not ready")

    if provider and provider in router.circuit_breakers:
        router.circuit_breakers[provider].reset()
        return {"message": f"Circuit breaker for provider '{provider}' reset to CLOSED"}
    elif not provider or provider == "all":
        for cb in router.circuit_breakers.values():
            cb.reset()
        return {"message": "All circuit breakers reset to CLOSED"}
    else:
        raise HTTPException(status_code=404, detail=f"Provider '{provider}' not found")


@app.post("/api/chaos/inject")
async def inject_chaos(config: ChaosFaultConfig):
    """
    Inject synthetic chaos fault (latency, 500 error, 429 rate limit, timeout, force open)
    to test circuit breaker tripping and automatic failover in real-time.
    """
    if config.fault_type == "force_open" and config.provider and router:
        if config.provider in router.circuit_breakers:
            router.circuit_breakers[config.provider].force_trip()
            return {"message": f"Circuit breaker for '{config.provider}' forcefully set to OPEN"}
    chaos_engine.inject_fault(config)
    return {"message": f"Fault '{config.fault_type}' injected successfully for '{config.provider or 'all'}'", "config": config}


@app.get("/api/chaos/status")
async def get_chaos_status():
    """Returns currently active chaos test faults."""
    return {"active_faults": chaos_engine.get_active_faults()}


@app.post("/api/chaos/clear")
async def clear_chaos():
    """Clears all active chaos faults."""
    chaos_engine.clear_faults()
    return {"message": "All chaos faults cleared successfully"}


@app.post("/api/health-probe")
async def trigger_health_probe(provider: str = Query(..., description="Provider to probe")):
    """
    Triggers an active health-probe recovery check for a provider.
    Transitions HALF_OPEN -> CLOSED on successful probes.
    """
    if not router:
        raise HTTPException(status_code=503, detail="Gateway not ready")
    return await router.probe_provider_health(provider)
