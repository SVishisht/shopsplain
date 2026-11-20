import os
import json
import time
import logging
from typing import Dict, Any, List, Optional
import litellm
from gateway.config import settings

logger = logging.getLogger("shopsplain.providers")

# Configure LiteLLM
litellm.drop_params = True
litellm.telemetry = False


class ProviderAdapter:
    """
    Adapter interfacing with LiteLLM for multi-provider routing (OpenAI, Anthropic, Gemini, Groq),
    with integrated Mock provider for offline testing, demos, and graceful degradation.
    """

    @classmethod
    async def call_provider(
        cls,
        provider: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 1500,
        response_format: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Executes an inference request against the designated provider using LiteLLM.
        """
        model_name = settings.provider_models.get(provider, "mock-shopping-assistant")

        # If mock provider or no API key is configured for the provider, use the local mock generator
        has_key = cls._has_api_key(provider)
        if provider == "mock" or not has_key:
            return await cls._mock_inference(provider, model_name, messages)

        # Actual LiteLLM call
        try:
            kwargs: Dict[str, Any] = {
                "model": model_name,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens
            }
            if response_format:
                kwargs["response_format"] = response_format

            # Apply API keys if present in settings
            if provider == "openai" and settings.openai_api_key:
                kwargs["api_key"] = settings.openai_api_key
            elif provider == "anthropic" and settings.anthropic_api_key:
                kwargs["api_key"] = settings.anthropic_api_key
            elif provider == "gemini" and settings.gemini_api_key:
                kwargs["api_key"] = settings.gemini_api_key

            response = await litellm.acompletion(**kwargs)
            content = response.choices[0].message.content
            return {
                "content": content,
                "model": model_name,
                "provider": provider,
                "usage": dict(getattr(response, "usage", {}))
            }
        except Exception as e:
            logger.error(f"LiteLLM error on provider '{provider}': {e}")
            raise e

    @classmethod
    async def health_probe(cls, provider: str) -> bool:
        """
        Executes a minimal lightweight probe to determine if provider is alive.
        Used by the health-probe recovery mechanism when circuit is HALF_OPEN.
        """
        probe_messages = [{"role": "user", "content": "ping"}]
        try:
            res = await cls.call_provider(provider, probe_messages, max_tokens=10)
            return bool(res and "content" in res)
        except Exception as e:
            logger.warning(f"Health probe check failed for '{provider}': {e}")
            return False

    @classmethod
    def _has_api_key(cls, provider: str) -> bool:
        if provider == "openai":
            return bool(os.getenv("OPENAI_API_KEY") or settings.openai_api_key)
        elif provider == "anthropic":
            return bool(os.getenv("ANTHROPIC_API_KEY") or settings.anthropic_api_key)
        elif provider == "gemini":
            return bool(os.getenv("GEMINI_API_KEY") or settings.gemini_api_key)
        elif provider == "groq":
            return bool(os.getenv("GROQ_API_KEY"))
        return False

    @classmethod
    async def _mock_inference(cls, provider: str, model_name: str, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        """
        Fallback generator that builds a plausible shopping answer locally.
        Simulates slight network transit (20ms).
        """
        import asyncio
        await asyncio.sleep(0.02)

        prompt_str = " ".join([m.get("content", "") for m in messages]).lower()

        # Check if this is a health probe ping
        if prompt_str.strip() == "ping":
            return {
                "content": "pong",
                "model": f"{model_name}-fallback",
                "provider": provider,
                "usage": {"total_tokens": 2}
            }

        # Check if chat or product analysis
        if "analyze" in prompt_str or "product" in prompt_str or "verdict" in prompt_str:
            mock_payload = {
                "verdict": "Consider",
                "score": 78,
                "summary": "Solid build and strong feature set for the price category, though warranty support has mixed feedback.",
                "pros": [
                    "Excellent price-to-performance ratio compared to tier-1 competitors",
                    "Durable physical build and premium materials mentioned by verified buyers",
                    "Intuitive setup and straightforward day-to-day usability"
                ],
                "cons": [
                    "Customer service response time can be slow for RMA requests",
                    "Companion software/app occasionally requires manual reconnection"
                ],
                "deal_assessment": "Fair Price",
                "fake_review_risk": "Low Risk",
                "fake_review_rationale": "Review distribution matches natural organic purchasing curves without suspicious repetitive phrasing clusters or incentivized disclosure spikes.",
                "price_analysis": "Priced within 6% of the 90-day historical average. No artificial price inflation detected prior to recent promotions.",
                "better_alternatives": [
                    "Anker PowerExpand Elite (if priority is maximum port bandwidth)",
                    "Baseus 65W GaN Series (if portability and compact footprint matter most)"
                ]
            }
            return {
                "content": json.dumps(mock_payload),
                "model": f"{model_name}-fallback",
                "provider": provider,
                "usage": {"total_tokens": 280}
            }

        # Default conversational chat mock
        return {
            "content": f"Based on the product specifications and verified buyer sentiment, this product represents dependable value. Is there a specific dimension (such as long-term durability, compatibility, or return policies) you'd like me to dive deeper into? (Answered via {provider.upper()} engine)",
            "model": f"{model_name}-fallback",
            "provider": provider,
            "usage": {"total_tokens": 65}
        }
