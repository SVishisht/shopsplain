import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

import redis
import hmac
import time as _time

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from gateway.config import settings
from gateway.schemas import (
    ProductData,
    ProductAnalysisResponse,
    ChatRequest,
    ChatResponse,
    ChaosFaultConfig,
    GatewayStatusResponse,
    BreakerEvent
)
from gateway.router import SelfHealingRouter, AllProvidersFailed
from gateway.shopping_service import ShoppingAssistantService
from gateway.chaos import chaos_engine
from gateway.metrics import get_latest_metrics, CONTENT_TYPE_LATEST
from gateway.circuit_breaker import recent_events
from gateway.providers import ProviderAdapter

STATIC_DIR = Path(__file__).parent / "static"
VERSION = "1.1.0"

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
            # Short timeouts: the breaker runs on the request path, and a slow Redis
            # should degrade to the in-memory breaker quickly, not stall every request.
            r = redis.from_url(
                settings.redis_url,
                socket_timeout=settings.redis_socket_timeout,
                socket_connect_timeout=settings.redis_socket_timeout,
            )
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


app = FastAPI(
    title="ShopSplain AI Shopping Gateway",
    description="Self-Healing Multi-Provider LLM Gateway with Redis Circuit Breaker & Chaos Testing",
    version=VERSION,
    lifespan=lifespan
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def serve_landing():
    """Landing page: what ShopSplain is, with a live break-it demo."""
    return FileResponse(STATIC_DIR / "landing.html", media_type="text/html")


@app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
async def serve_dashboard():
    """Operator console for breakers, chaos and analysis."""
    return FileResponse(STATIC_DIR / "dashboard.html", media_type="text/html")


@app.get("/demo-store", response_class=HTMLResponse, include_in_schema=False)
async def serve_demo_store():
    """Sample product pages for trying the Chrome extension."""
    return FileResponse(STATIC_DIR / "demo-store.html", media_type="text/html")


# Enable CORS for Chrome Extension and local web dashboards
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _redis_alive() -> bool:
    if not redis_client:
        return False
    try:
        return bool(redis_client.ping())
    except Exception:
        return False


def require_operator(x_admin_token: Optional[str] = Header(None)):
    """Operator actions are open locally; on a public deployment set ADMIN_TOKEN."""
    if settings.admin_token and not hmac.compare_digest(x_admin_token or "", settings.admin_token):
        raise HTTPException(status_code=401, detail="This action needs the operator token (X-Admin-Token header)")
    forget_status()


_rate_local: dict = {}
_status_cache = None


def forget_status():
    global _status_cache
    _status_cache = None


def client_ip(request: Request) -> str:
    # Behind a host's proxy (Render, Fly, ...) the client is the first X-Forwarded-For entry.
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


def rate_limit(request: Request):
    """Per-IP limit on the endpoints that can reach a paid-or-capped AI provider."""
    limit, window = settings.rate_limit_requests, settings.rate_limit_window_seconds
    if limit <= 0:
        return
    bucket = int(_time.time() // window)
    key = f"rl:{client_ip(request)}:{bucket}"
    count = None
    if redis_client is not None:
        try:
            pipe = redis_client.pipeline()
            pipe.incr(key)
            pipe.expire(key, window)
            count = int(pipe.execute()[0])
        except Exception:
            count = None
    if count is None:
        _rate_local[key] = _rate_local.get(key, 0) + 1
        count = _rate_local[key]
        if len(_rate_local) > 5000:
            _rate_local.clear()
    if count > limit:
        retry = int(window - (_time.time() % window)) + 1
        raise HTTPException(status_code=429, detail="Too many requests from this address. Try again later.",
                            headers={"Retry-After": str(retry)})


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "ShopSplain Gateway",
        "version": VERSION,
        "redis_connected": _redis_alive(),
        "chaos_enabled": settings.enable_chaos,
        "operator_locked": bool(settings.admin_token),
    }


@app.get("/metrics")
def prometheus_metrics():
    """Prometheus scrape endpoint."""
    return Response(content=get_latest_metrics(), media_type=CONTENT_TYPE_LATEST)


@app.post("/api/analyze-product", response_model=ProductAnalysisResponse, dependencies=[Depends(rate_limit)])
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
    except AllProvidersFailed as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.error(f"Error analyzing product: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/chat", response_model=ChatResponse, dependencies=[Depends(rate_limit)])
async def chat_endpoint(request: ChatRequest):
    """
    Interactive shopping assistant conversation endpoint.
    """
    if not shopping_service:
        raise HTTPException(status_code=503, detail="Gateway not fully initialized")
    if not request.messages:
        raise HTTPException(status_code=422, detail="messages must contain at least one message")
    try:
        return await shopping_service.chat_about_product(
            messages=request.messages,
            product=request.product_context
        )
    except AllProvidersFailed as e:
        raise HTTPException(status_code=503, detail=str(e))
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

    # Dashboards poll this. Each build costs about ten Redis commands, so on a
    # free Redis plan reuse one for STATUS_CACHE_SECONDS. Operator actions clear it.
    global _status_cache
    now = _time.monotonic()
    if _status_cache and _status_cache[0] is router and now - _status_cache[1] < settings.status_cache_seconds:
        return _status_cache[2]

    cb_statuses = {
        name: cb.get_status()
        for name, cb in router.circuit_breakers.items()
    }
    status = GatewayStatusResponse(
        gateway_version=VERSION,
        circuit_breakers=cb_statuses,
        active_routing_rules=settings.routing_chains,
        chaos_active=len(chaos_engine.get_active_faults()) > 0,
        active_faults=chaos_engine.get_active_faults(),
        providers_live={name: ProviderAdapter.is_live(name) or name == "mock" for name in router.circuit_breakers},
        providers_available={name: ProviderAdapter.is_available(name) for name in router.circuit_breakers},
        quota_today=router.quota.snapshot([n for n in router.circuit_breakers if ProviderAdapter.is_live(n)]),
        chaos_enabled=settings.enable_chaos,
        operator_locked=bool(settings.admin_token),
        redis_connected=_redis_alive()
    )
    _status_cache = (router, now, status)
    return status


@app.get("/api/events", response_model=List[BreakerEvent])
async def get_breaker_events(limit: int = Query(30, ge=1, le=200)):
    """Most recent circuit breaker transitions across all gateway instances, newest first."""
    return recent_events(redis_client, limit=limit)


@app.post("/api/circuit-breaker/reset", dependencies=[Depends(require_operator)])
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


def _require_chaos():
    if not settings.enable_chaos:
        raise HTTPException(status_code=403, detail="Chaos testing is disabled on this gateway (ENABLE_CHAOS=false)")


@app.post("/api/chaos/inject", dependencies=[Depends(_require_chaos), Depends(require_operator)])
async def inject_chaos(config: ChaosFaultConfig):
    """
    Inject synthetic chaos fault (latency, 500 error, 429 rate limit, timeout, force open)
    to test circuit breaker tripping and automatic failover in real-time.
    """
    if config.fault_type == "force_open" and config.provider and router:
        if config.provider in router.circuit_breakers:
            router.circuit_breakers[config.provider].force_trip()
            return {"message": f"Circuit breaker for '{config.provider}' forcefully set to OPEN"}
    if config.provider and config.provider != "all" and router and config.provider not in router.circuit_breakers:
        raise HTTPException(status_code=404, detail=f"Provider '{config.provider}' not found")
    chaos_engine.inject_fault(config)
    return {"message": f"Fault '{config.fault_type}' injected successfully for '{config.provider or 'all'}'", "config": config}


@app.get("/api/chaos/status")
async def get_chaos_status():
    """Returns currently active chaos test faults."""
    return {"active_faults": chaos_engine.get_active_faults()}


@app.post("/api/chaos/clear", dependencies=[Depends(_require_chaos), Depends(require_operator)])
async def clear_chaos(provider: Optional[str] = Query(None, description="Clear only this provider's fault")):
    """Clears active chaos faults: one provider's, or all of them."""
    chaos_engine.clear_faults(provider)
    if provider:
        return {"message": f"Chaos fault cleared for '{provider}'"}
    return {"message": "All chaos faults cleared successfully"}


@app.post("/api/health-probe", dependencies=[Depends(require_operator)])
async def trigger_health_probe(provider: str = Query(..., description="Provider to probe")):
    """
    Triggers an active health-probe recovery check for a provider.
    Transitions HALF_OPEN -> CLOSED on successful probes.
    """
    if not router:
        raise HTTPException(status_code=503, detail="Gateway not ready")
    if provider not in router.circuit_breakers:
        raise HTTPException(status_code=404, detail=f"Provider '{provider}' not found")
    return await router.probe_provider_health(provider)
