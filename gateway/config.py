import os
from typing import Dict, List
from pydantic_settings import BaseSettings


class GatewaySettings(BaseSettings):
    # Gateway settings
    host: str = "0.0.0.0"
    port: int = 8000
    environment: str = os.getenv("ENVIRONMENT", "development")
    
    # Redis configuration
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    use_redis: bool = os.getenv("USE_REDIS", "true").lower() == "true"
    
    # Circuit Breaker thresholds
    cb_failure_threshold: int = int(os.getenv("CB_FAILURE_THRESHOLD", "3"))
    cb_cooldown_seconds: float = float(os.getenv("CB_COOLDOWN_SECONDS", "5.0"))
    cb_success_threshold: int = int(os.getenv("CB_SUCCESS_THRESHOLD", "2"))
    
    # Provider Model Mapping for LiteLLM
    provider_models: Dict[str, str] = {
        "openai": os.getenv("MODEL_OPENAI", "gpt-4o-mini"),
        "anthropic": os.getenv("MODEL_ANTHROPIC", "claude-3-5-haiku-20241022"),
        "gemini": os.getenv("MODEL_GEMINI", "gemini/gemini-1.5-flash"),
        "groq": os.getenv("MODEL_GROQ", "groq/llama-3.3-70b-versatile"),
        "mock": "mock-shopping-assistant"
    }

    # API Keys (optional; if not set, gateway falls back to the mock provider)
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")

    # Multi-provider Routing Chains per task
    routing_chains: Dict[str, List[str]] = {
        "product_analysis": ["openai", "anthropic", "gemini", "mock"],
        "sentiment_audit": ["anthropic", "openai", "gemini", "mock"],
        "price_check": ["gemini", "openai", "mock"],
        "chat": ["openai", "gemini", "anthropic", "mock"],
        "default": ["openai", "anthropic", "gemini", "mock"]
    }


settings = GatewaySettings()
