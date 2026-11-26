"""Free-to-run guards: answer cache and per-provider daily caps."""

import json
from types import SimpleNamespace

import fakeredis
import litellm
import pytest

from gateway.budget import AnswerCache, DailyQuota, fingerprint
from gateway.config import settings
from gateway.router import SelfHealingRouter
from gateway.schemas import ChatMessage, ProductData
from gateway.shopping_service import ShoppingAssistantService

VERDICT = {
    "verdict": "Consider", "score": 71, "summary": "Decent.", "pros": ["Good battery"], "cons": ["Bulky"],
    "deal_assessment": "Fair Price", "fake_review_risk": "Low Risk",
    "fake_review_rationale": "Looks organic.", "price_analysis": "Fair.", "better_alternatives": [],
}


@pytest.fixture
def live_gemini(monkeypatch):
    """Pretend only Gemini has a key, and count calls to the 'network'."""
    for key in ("openai_api_key", "anthropic_api_key", "groq_api_key"):
        monkeypatch.setattr(settings, key, "")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "simulate_missing_providers", None)
    calls = []

    async def fake_completion(**kwargs):
        calls.append(kwargs["model"])
        is_json = kwargs.get("response_format") is not None
        content = json.dumps(VERDICT) if is_json else "It's fairly priced."
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))], usage={})

    monkeypatch.setattr(litellm, "acompletion", fake_completion)
    return calls


def service(limits=None, monkeypatch=None):
    if limits is not None:
        monkeypatch.setattr(settings, "daily_request_limits", limits)
    r = fakeredis.FakeRedis(server=fakeredis.FakeServer())
    return ShoppingAssistantService(router=SelfHealingRouter(redis_client=r))


PRODUCT = ProductData(title="Test Kettle 1.7L", price=30, rating=4.4, review_count=900, url="https://shop.example/kettle?ref=a")


def test_fingerprint_ignores_case_and_spacing():
    assert fingerprint("chat", "Is  this a GOOD price?") == fingerprint("chat", "is this a good price?")
    assert fingerprint("chat", "a") != fingerprint("chat", "b")


@pytest.mark.asyncio
async def test_second_analysis_is_served_from_cache(live_gemini, monkeypatch):
    svc = service(monkeypatch=monkeypatch)
    first = await svc.analyze_product(PRODUCT)
    assert first.provider_used == "gemini" and not first.cached and not first.simulated
    # Same product reached through a different URL: still a cache hit
    second = await svc.analyze_product(PRODUCT.model_copy(update={"url": "https://shop.example/kettle?ref=b"}))
    assert second.cached and second.verdict == first.verdict and second.score == 71
    assert len(live_gemini) == 1


@pytest.mark.asyncio
async def test_quick_question_is_cached_but_conversations_are_not(live_gemini, monkeypatch):
    svc = service(monkeypatch=monkeypatch)
    q = [ChatMessage(role="user", content="Is the price fair?")]
    await svc.chat_about_product(q, PRODUCT)
    again = await svc.chat_about_product([ChatMessage(role="user", content="is the price fair? ")], PRODUCT)
    assert again.cached and len(live_gemini) == 1
    convo = q + [ChatMessage(role="assistant", content="Yes."), ChatMessage(role="user", content="Why?")]
    reply = await svc.chat_about_product(convo, PRODUCT)
    assert not reply.cached and len(live_gemini) == 2


@pytest.mark.asyncio
async def test_rules_engine_answers_are_not_cached(monkeypatch):
    for key in ("openai_api_key", "anthropic_api_key", "gemini_api_key", "groq_api_key"):
        monkeypatch.setattr(settings, key, "")
    svc = service(monkeypatch=monkeypatch)
    await svc.analyze_product(PRODUCT)
    second = await svc.analyze_product(PRODUCT)
    assert second.simulated and not second.cached


@pytest.mark.asyncio
async def test_daily_cap_skips_provider_without_tripping_breaker(live_gemini, monkeypatch):
    monkeypatch.setattr(settings, "cache_ttl_seconds", 0)  # force every request to the router
    svc = service(limits={"gemini": 2}, monkeypatch=monkeypatch)
    for _ in range(2):
        assert (await svc.analyze_product(PRODUCT)).provider_used == "gemini"
    third = await svc.analyze_product(PRODUCT)
    assert third.provider_used == "mock"
    assert any("daily free-tier cap" in h for h in third.failover_history)
    assert len(live_gemini) == 2
    assert svc.router.get_circuit_breaker("gemini").get_status().failure_count == 0


def test_quota_falls_back_to_memory_when_redis_is_down():
    server = fakeredis.FakeServer()
    quota = DailyQuota(fakeredis.FakeRedis(server=server), {"groq": 1})
    server.connected = False
    assert quota.has_room("groq")
    quota.consume("groq")
    assert not quota.has_room("groq")


def test_cache_memory_fallback_and_expiry(monkeypatch):
    cache = AnswerCache(None, ttl_seconds=60)
    cache.set("k", {"a": 1})
    assert cache.get("k") == {"a": 1}
    monkeypatch.setattr("gateway.budget.time.time", lambda: 10 ** 12)
    assert cache.get("k") is None
