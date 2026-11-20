import pytest
import fakeredis
from fastapi.testclient import TestClient
from gateway.main import app
import gateway.main as main_module


@pytest.fixture
def client():
    # Setup testclient with fake redis
    server = fakeredis.FakeServer()
    fake_r = fakeredis.FakeRedis(server=server)
    main_module.redis_client = fake_r
    from gateway.router import SelfHealingRouter
    from gateway.shopping_service import ShoppingAssistantService
    main_module.router = SelfHealingRouter(redis_client=fake_r)
    main_module.shopping_service = ShoppingAssistantService(router=main_module.router)

    with TestClient(app) as c:
        yield c


def test_health_endpoint(client):
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "healthy"
    assert data["service"] == "ShopSplain Gateway"


def test_dashboard_endpoint(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "ShopSplain AI Gateway" in res.text
    res2 = client.get("/dashboard")
    assert res2.status_code == 200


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
