import json

import fakeredis
import pytest

from gateway import rules_engine
from gateway.config import settings
from gateway.router import SelfHealingRouter

GOOD = {
    "title": "Sony WH-1000XM5 Wireless Noise Canceling Headphones",
    "price": 298.0,
    "original_price": 399.99,
    "rating": 4.6,
    "review_count": 8920,
    "seller": "Amazon.com",
    "features": ["Industry-leading noise cancellation", "30-hour battery life"],
    "reviews": [
        {"rating": 5, "title": "Flights are silent", "content": "Wore them on a 14 hour flight and the cabin noise vanished.", "verified_purchase": True},
        {"rating": 4, "title": "Great but bulky", "content": "Sound is excellent. The case is bigger than the XM4 case.", "verified_purchase": True},
        {"rating": 3, "title": "Hinge doesn't fold", "content": "Great sound but the hinge doesn't fold flat into a small case.", "verified_purchase": True},
    ],
}

SHADY = {
    "title": "Pro Max Wireless Earbuds 2026 Edition",
    "price": 19.99,
    "original_price": 149.99,
    "rating": 4.9,
    "review_count": 31,
    "seller": "BestDealz Global",
    "reviews": [
        {"rating": 5, "title": "Amazing product", "content": "Best product ever, highly recommend!", "verified_purchase": False},
        {"rating": 5, "title": "Love it", "content": "Best product ever, must buy", "verified_purchase": False},
        {"rating": 5, "title": "5 stars", "content": "I received this product free in exchange for my honest review.", "verified_purchase": False},
        {"rating": 1, "title": "Stopped working", "content": "Stopped working after two days, left ear died.", "verified_purchase": True},
    ],
}


def test_extract_product_from_prompt():
    prompt = f"Analyze this.\n{rules_engine.PRODUCT_MARKER} {json.dumps(GOOD)}\nThanks"
    assert rules_engine.extract_product(prompt)["title"] == GOOD["title"]
    assert rules_engine.extract_product("no product here") is None


def test_good_product_scores_well():
    result = rules_engine.analyze(GOOD)
    assert result["verdict"] in ("Strong Buy", "Consider")
    assert result["deal_assessment"] == "Great Deal"
    assert result["fake_review_risk"] == "Low Risk"
    assert result["score"] >= 70


def test_shady_product_is_flagged():
    result = rules_engine.analyze(SHADY)
    assert result["fake_review_risk"] == "High Risk - Suspicious Patterns"
    assert result["deal_assessment"].startswith("Suspiciously Cheap")
    assert result["verdict"] in ("Caution", "Do Not Buy")
    assert "exchange" in result["fake_review_rationale"] or "free" in result["fake_review_rationale"]


def test_scores_differ_between_products():
    assert rules_engine.analyze(GOOD)["score"] - rules_engine.analyze(SHADY)["score"] >= 30


def test_overpriced_detection():
    deal, text = rules_engine.deal_signal({"price": 120, "original_price": 100})
    assert deal == "Overpriced"
    assert "above" in text


def test_chat_reply_routes_by_intent():
    assert "look manufactured" in rules_engine.chat_reply(SHADY, "are the reviews fake?")
    assert "%" in rules_engine.chat_reply(GOOD, "is this a good price?")
    assert "offline" in rules_engine.chat_reply(GOOD, "any alternatives?")


@pytest.mark.asyncio
async def test_unconfigured_providers_skipped_when_simulation_off(monkeypatch):
    monkeypatch.setattr(settings, "simulate_missing_providers", False)
    router = SelfHealingRouter(redis_client=fakeredis.FakeRedis(server=fakeredis.FakeServer()))
    result = await router.execute_request("product_analysis", [{"role": "user", "content": "Analyze product"}])
    assert result["provider_used"] == "mock"
    assert result["simulated"] is False
    assert any("no API key" in h for h in result["failover_history"])
    # Skipping an unconfigured provider must not count against its breaker
    assert router.get_circuit_breaker("openai").get_status().failure_count == 0


@pytest.mark.asyncio
async def test_simulated_flag_when_key_missing(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")
    router = SelfHealingRouter(redis_client=fakeredis.FakeRedis(server=fakeredis.FakeServer()))
    result = await router.execute_request("product_analysis", [{"role": "user", "content": "Analyze product"}])
    assert result["provider_used"] == "openai"
    assert result["simulated"] is True
    assert result["model_used"] == "shopsplain-rules-v1"


def test_auto_simulation_only_when_no_keys(monkeypatch):
    from gateway.providers import ProviderAdapter
    monkeypatch.setattr(settings, "simulate_missing_providers", None)
    for key in ("openai_api_key", "anthropic_api_key", "gemini_api_key", "groq_api_key"):
        monkeypatch.setattr(settings, key, "")
    # No keys at all: demo mode, every engine is simulated
    assert ProviderAdapter.is_available("openai") is True

    # One free key set: keyless engines are skipped so traffic reaches the real one
    monkeypatch.setattr(settings, "groq_api_key", "gsk_test")
    assert ProviderAdapter.is_available("openai") is False
    assert ProviderAdapter.is_available("groq") is True
    assert ProviderAdapter.is_available("mock") is True

    # Explicit setting wins over auto
    monkeypatch.setattr(settings, "simulate_missing_providers", True)
    assert ProviderAdapter.is_available("openai") is True
