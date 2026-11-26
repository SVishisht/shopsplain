"""Splain's voice: consistent, fact-based, and never changing the facts."""

import json
from types import SimpleNamespace

import fakeredis
import litellm
import pytest

from gateway import persona, rules_engine
from gateway.config import settings
from gateway.router import SelfHealingRouter
from gateway.schemas import ChatMessage, ProductData
from gateway.shopping_service import ShoppingAssistantService
from tests.test_rules_engine import GOOD, SHADY


def test_voice_is_deterministic_and_keeps_capitals():
    a = persona.voice("Pro Max Earbuds score 28/100.", seed="q1")
    assert a == persona.voice("Pro Max Earbuds score 28/100.", seed="q1")
    assert "Pro Max Earbuds score 28/100." in a        # facts untouched, capitals kept
    assert a != "Pro Max Earbuds score 28/100."         # but it has his voice


def test_every_analysis_has_a_fact_based_nerd_note():
    for product in (GOOD, SHADY):
        note = rules_engine.analyze(product)["nerd_note"]
        assert note.startswith("Um, actually,")
    assert "$149.99" in rules_engine.analyze(SHADY)["nerd_note"]   # cites the real list price
    assert "8,920" in rules_engine.analyze(GOOD)["nerd_note"]      # and the real review count


def test_offline_chat_has_voice_but_same_facts():
    reply = rules_engine.chat_reply(SHADY, "Is the price fair?")
    assert "87%" in reply and "$19.99" in reply
    assert reply.startswith(("Um, actually.", "Technically speaking:", "*pushes glasses up*", "Okay, so."))


@pytest.fixture
def live_gemini(monkeypatch):
    for key in ("openai_api_key", "anthropic_api_key", "groq_api_key"):
        monkeypatch.setattr(settings, key, "")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "simulate_missing_providers", None)
    seen = {}

    async def fake_completion(**kwargs):
        seen.setdefault("messages", []).append(kwargs["messages"])
        if kwargs.get("response_format"):
            body = {"verdict": "Consider", "score": 70, "summary": "Fine.", "pros": [], "cons": [],
                    "deal_assessment": "Fair Price", "fake_review_risk": "Low Risk",
                    "fake_review_rationale": "Organic.", "price_analysis": "Fair.",
                    "nerd_note": seen.get("note", "")}
            content = json.dumps(body)
        else:
            content = "Um, actually, it's fairly priced."
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))], usage={})

    monkeypatch.setattr(litellm, "acompletion", fake_completion)
    return seen


def svc():
    return ShoppingAssistantService(router=SelfHealingRouter(redis_client=fakeredis.FakeRedis(server=fakeredis.FakeServer())))


PRODUCT = ProductData(**{k: v for k, v in SHADY.items()})


@pytest.mark.asyncio
async def test_prompts_carry_the_persona(live_gemini):
    s = svc()
    await s.analyze_product(PRODUCT)
    await s.chat_about_product([ChatMessage(role="user", content="Is it worth it?")], PRODUCT)
    analysis_prompt = live_gemini["messages"][0][1]["content"]
    chat_system = live_gemini["messages"][1][0]["content"]
    assert '"nerd_note"' in analysis_prompt and "Never invent facts" in analysis_prompt
    assert chat_system.startswith("You are Splain")


@pytest.mark.asyncio
async def test_model_note_used_when_in_voice(live_gemini):
    live_gemini["note"] = "Um, actually, 3 of 4 reviews are unverified."
    res = await svc().analyze_product(PRODUCT)
    assert res.nerd_note == "Um, actually, 3 of 4 reviews are unverified."


@pytest.mark.asyncio
async def test_missing_or_off_voice_note_falls_back_to_facts(live_gemini):
    live_gemini["note"] = "This product is great!!!"
    res = await svc().analyze_product(PRODUCT)
    assert res.nerd_note == rules_engine.analyze(SHADY)["nerd_note"]
