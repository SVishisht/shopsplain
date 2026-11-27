import pytest
import fakeredis
from fastapi.testclient import TestClient
from gateway.main import app
import gateway.main as main_module


@pytest.fixture
def client():
    """TestClient wired to a fresh fakeredis.

    The app's lifespan connects to Redis on startup, so the fake client is swapped
    in after startup; otherwise these tests would silently run in-memory breakers.
    """
    from gateway.router import SelfHealingRouter
    from gateway.shopping_service import ShoppingAssistantService
    from gateway.chaos import chaos_engine

    server = fakeredis.FakeServer()
    fake_r = fakeredis.FakeRedis(server=server)
    with TestClient(app) as c:
        main_module.redis_client = fake_r
        main_module.router = SelfHealingRouter(redis_client=fake_r)
        main_module.shopping_service = ShoppingAssistantService(router=main_module.router)
        chaos_engine.clear_faults()
        yield c
        chaos_engine.clear_faults()


def test_health_endpoint(client):
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "healthy"
    assert data["service"] == "ShopSplain Gateway"


def test_landing_and_dashboard_pages(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "Should you buy it?" in res.text
    res2 = client.get("/dashboard")
    assert res2.status_code == 200
    assert "ShopSplain AI Gateway" in res2.text
    assert client.get("/demo-store").status_code == 200
    for asset in ("shopsplain.css", "gateway-client.js", "receipt.js", "demo-data.js",
                  "fonts/big-shoulders-display-latin-900-normal.woff2"):
        assert client.get(f"/static/{asset}").status_code == 200, asset


def test_prometheus_metrics_endpoint(client):
    res = client.get("/metrics")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/plain")
    content = res.text
    assert "circuit_breaker_state" in content
    assert "llm_requests_total" in content


def test_analyze_product_endpoint(client):
    payload = {
        "title": "Sony WH-1000XM5 Wireless Noise Canceling Headphones",
        "price": 348.00,
        "currency": "USD",
        "rating": 4.6,
        "review_count": 8920,
        "seller": "Amazon.com",
        "features": [
            "Industry Leading noise cancellation-two processors",
            "Magnificent Sound, engineered to perfection with Integrated Processor V1",
            "Crystal clear hands-free calling with 4 beamforming microphones",
            "Up to 30-hour battery life with quick charging"
        ],
        "reviews": [
            {
                "rating": 5.0,
                "title": "Unbelievable ANC",
                "content": "The noise cancelling is scary good. Flights are completely silent.",
                "verified_purchase": True
            },
            {
                "rating": 3.0,
                "title": "Doesn't fold like XM4",
                "content": "Great sound but the hinge doesn't fold flat into a small case.",
                "verified_purchase": True
            }
        ]
    }

    res = client.post("/api/analyze-product", json=payload)
    assert res.status_code == 200
    data = res.json()

    assert "verdict" in data
    assert 0 <= data["score"] <= 100
    assert len(data["pros"]) > 0
    assert len(data["cons"]) > 0
    assert "deal_assessment" in data
    assert "fake_review_risk" in data
    assert "provider_used" in data
    assert data["latency_ms"] >= 0


def test_chat_endpoint(client):
    payload = {
        "messages": [
            {"role": "user", "content": "Is this good for long flights?"}
        ],
        "product_context": {
            "title": "Sony WH-1000XM5",
            "price": 348.00,
            "rating": 4.6
        }
    }

    res = client.post("/api/chat", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert "reply" in data
    assert len(data["reply"]) > 0
    assert "provider_used" in data


def test_provider_status_and_circuit_reset(client):
    # Check status
    res = client.get("/api/providers/status")
    assert res.status_code == 200
    status_data = res.json()
    assert "circuit_breakers" in status_data
    assert "openai" in status_data["circuit_breakers"]

    # Reset circuit breaker
    reset_res = client.post("/api/circuit-breaker/reset?provider=openai")
    assert reset_res.status_code == 200
    assert "reset to CLOSED" in reset_res.json()["message"]


def test_chaos_endpoints(client):
    # Inject fault
    fault_payload = {
        "provider": "openai",
        "fault_type": "latency",
        "latency_seconds": 0.05,
        "probability": 1.0
    }
    inj_res = client.post("/api/chaos/inject", json=fault_payload)
    assert inj_res.status_code == 200

    # Get status
    stat_res = client.get("/api/chaos/status")
    assert stat_res.status_code == 200
    assert len(stat_res.json()["active_faults"]) == 1

    # Clear faults
    clear_res = client.post("/api/chaos/clear")
    assert clear_res.status_code == 200

    # Verify cleared
    stat_res2 = client.get("/api/chaos/status")
    assert len(stat_res2.json()["active_faults"]) == 0


def test_responses_flag_simulated_answers(client):
    res = client.post("/api/analyze-product", json={"title": "Test kettle", "price": 30, "rating": 4.2, "review_count": 120})
    data = res.json()
    # No API keys in tests, so whichever engine answered, the rules engine produced it
    assert data["simulated"] is True or data["provider_used"] == "mock"
    assert data["model_used"] == "shopsplain-rules-v1"


def test_events_endpoint_records_transitions(client):
    client.post("/api/circuit-breaker/reset")
    client.post("/api/chaos/inject", json={"provider": "gemini", "fault_type": "force_open"})
    events = client.get("/api/events?limit=5").json()
    assert events[0]["provider"] == "gemini"
    assert events[0]["to_state"] == "OPEN"
    assert events[0]["reason"] == "forced"


def test_clear_single_provider_fault(client):
    client.post("/api/chaos/inject", json={"provider": "openai", "fault_type": "error"})
    client.post("/api/chaos/inject", json={"provider": "anthropic", "fault_type": "error"})
    client.post("/api/chaos/clear?provider=openai")
    remaining = [f["provider"] for f in client.get("/api/chaos/status").json()["active_faults"]]
    assert remaining == ["anthropic"]
    client.post("/api/chaos/clear")


def test_unknown_provider_is_404(client):
    assert client.post("/api/chaos/inject", json={"provider": "nope", "fault_type": "error"}).status_code == 404
    assert client.post("/api/health-probe?provider=nope").status_code == 404


def test_all_engines_down_returns_503(client):
    client.post("/api/chaos/inject", json={"provider": "all", "fault_type": "error"})
    try:
        res = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]})
        assert res.status_code == 503
    finally:
        client.post("/api/chaos/clear")
        client.post("/api/circuit-breaker/reset")


def test_status_reports_storage_and_live_flags(client):
    data = client.get("/api/providers/status").json()
    assert data["redis_connected"] is True
    assert data["circuit_breakers"]["openai"]["storage"] == "redis"
    assert data["providers_live"]["mock"] is True
    assert data["providers_available"]["mock"] is True


def test_chaos_can_be_disabled(client, monkeypatch):
    from gateway.config import settings
    monkeypatch.setattr(settings, "enable_chaos", False)
    res = client.post("/api/chaos/inject", json={"provider": "openai", "fault_type": "error"})
    assert res.status_code == 403
    assert client.get("/api/chaos/status").status_code == 200  # read-only status stays available


def test_operator_token_guards_actions(client, monkeypatch):
    from gateway.config import settings
    monkeypatch.setattr(settings, "admin_token", "s3cret")
    assert client.post("/api/circuit-breaker/reset").status_code == 401
    assert client.post("/api/health-probe?provider=mock").status_code == 401
    assert client.post("/api/chaos/inject", json={"provider": "openai", "fault_type": "error"}).status_code == 401
    ok = client.post("/api/circuit-breaker/reset", headers={"X-Admin-Token": "s3cret"})
    assert ok.status_code == 200
    health = client.get("/health").json()
    assert health["operator_locked"] is True and health["chaos_enabled"] is True


def test_rate_limit_per_client(client, monkeypatch):
    from gateway.config import settings
    monkeypatch.setattr(settings, "rate_limit_requests", 2)
    body = {"messages": [{"role": "user", "content": "hi"}]}
    hdr = {"X-Forwarded-For": "203.0.113.9"}
    assert client.post("/api/chat", json=body, headers=hdr).status_code == 200
    assert client.post("/api/chat", json=body, headers=hdr).status_code == 200
    blocked = client.post("/api/chat", json=body, headers=hdr)
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
    # a different client is unaffected
    assert client.post("/api/chat", json=body, headers={"X-Forwarded-For": "198.51.100.4"}).status_code == 200


def test_status_is_briefly_cached_but_actions_refresh_it(client):
    first = client.get("/api/providers/status").json()
    client.post("/api/chaos/inject", json={"provider": "gemini", "fault_type": "force_open"})
    after = client.get("/api/providers/status").json()
    assert first["circuit_breakers"]["gemini"]["state"] == "CLOSED"
    assert after["circuit_breakers"]["gemini"]["state"] == "OPEN"


def test_rate_limit_ignores_a_spoofed_forwarded_for(client, monkeypatch):
    from gateway.config import settings
    monkeypatch.setattr(settings, "rate_limit_requests", 2)
    body = {"messages": [{"role": "user", "content": "hi"}]}
    # The proxy appends the real address; whatever the client put in front changes nothing.
    codes = [client.post("/api/chat", json=body,
                         headers={"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.50"}).status_code
             for i in range(3)]
    assert codes == [200, 200, 429]


def test_operator_actions_locked_in_production_without_token(client, monkeypatch):
    from gateway.config import settings
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "admin_token", "")
    assert client.post("/api/circuit-breaker/reset").status_code == 403


def test_redis_password_is_not_logged():
    from gateway.main import _redact_url
    shown = _redact_url("rediss://default:hunter2secret@eu1-example.upstash.io:6379")
    assert "hunter2secret" not in shown and "upstash.io:6379" in shown
