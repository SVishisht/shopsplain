import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

import litellm

from gateway import rules_engine
from gateway.config import settings

logger = logging.getLogger("shopsplain.providers")

litellm.drop_params = True
litellm.telemetry = False

LIVE_PROVIDERS = ("openai", "anthropic", "gemini", "groq")


class ProviderNotConfigured(Exception):
    """The provider has no API key and simulation is switched off."""

    def __init__(self, provider: str):
        self.provider = provider
        super().__init__(f"Provider '{provider}' has no API key configured")


class ProviderAdapter:
    """
    Calls LLM providers through LiteLLM.

    The `mock` provider, and any provider without an API key while simulation is
    on (see GatewaySettings.simulation_enabled), are answered by the offline rules engine.
    Those results carry `simulated: True` so nothing downstream mistakes them for a
    live model.
    """

    @classmethod
    def is_live(cls, provider: str) -> bool:
        return provider in LIVE_PROVIDERS and bool(settings.api_key_for(provider))

    @classmethod
    def is_available(cls, provider: str) -> bool:
        return provider == "mock" or cls.is_live(provider) or settings.simulation_enabled

    @classmethod
    async def call_provider(
        cls,
        provider: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 1500,
        response_format: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if provider == "mock":
            return await cls._mock_inference(provider, messages, simulated=False)
        if not cls.is_live(provider):
            if settings.simulation_enabled:
                return await cls._mock_inference(provider, messages, simulated=True)
            raise ProviderNotConfigured(provider)

        model_name = settings.provider_models[provider]
        kwargs: Dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "api_key": settings.api_key_for(provider),
            "timeout": 30,
        }
        if response_format:
            kwargs["response_format"] = response_format
        try:
            response = await litellm.acompletion(**kwargs)
        except Exception as e:
            logger.error("LiteLLM error on provider '%s': %s", provider, e)
            raise
        return {
            "content": response.choices[0].message.content,
            "model": model_name,
            "provider": provider,
            "simulated": False,
            "usage": dict(getattr(response, "usage", {}) or {}),
        }

    @classmethod
    async def health_probe(cls, provider: str) -> bool:
        """Minimal request used to test a recovering provider."""
        try:
            res = await cls.call_provider(provider, [{"role": "user", "content": "ping"}], max_tokens=5)
            return bool(res and res.get("content"))
        except Exception as e:
            logger.warning("Health probe failed for '%s': %s", provider, e)
            return False

    @classmethod
    async def _mock_inference(cls, provider: str, messages: List[Dict[str, str]],
                              simulated: bool) -> Dict[str, Any]:
        """Answer with the offline rules engine (≈20 ms, to look like a network hop)."""
        await asyncio.sleep(0.02)
        model = settings.provider_models["mock"]
        full_prompt = "\n".join(m.get("content", "") for m in messages)
        user_turns = [m.get("content", "") for m in messages if m.get("role") == "user"]
        last_user = user_turns[-1] if user_turns else ""

        if last_user.strip().lower() == "ping":
            content = "pong"
        else:
            product = rules_engine.extract_product(full_prompt)
            wants_json = any(w in full_prompt.lower() for w in ("analyze", "analyse", "verdict"))
            is_chat = any(m.get("role") == "assistant" for m in messages) or "shopping assistant" in full_prompt.lower()
            if wants_json and not is_chat:
                content = json.dumps(rules_engine.analyze(product or {"title": "This product"}))
            else:
                content = rules_engine.chat_reply(product, last_user)

        return {
            "content": content,
            "model": model,
            "provider": provider,
            "simulated": simulated,
            "usage": {"total_tokens": 0},
        }
