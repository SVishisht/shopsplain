from typing import Dict, List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class GatewaySettings(BaseSettings):
    """Gateway configuration.

    Values come from environment variables (case-insensitive, e.g. REDIS_URL) or a
    `.env` file in the working directory. Real environment variables win over `.env`.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Gateway
    host: str = "0.0.0.0"
    port: int = 8000
    environment: str = "development"

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    use_redis: bool = True
    redis_socket_timeout: float = 0.5

    # Circuit breaker
    cb_failure_threshold: int = 3
    cb_cooldown_seconds: float = 5.0
    cb_success_threshold: int = 2
    cb_half_open_max_calls: int = 1
    cb_canary_lease_seconds: float = 30.0

    # Chaos endpoints let anyone who can reach the gateway break it on purpose.
    # Great for demos; switch off (ENABLE_CHAOS=false) anywhere real users depend on it.
    enable_chaos: bool = True

    # Providers. When a key is missing and SIMULATE_MISSING_PROVIDERS is true, that
    # provider is answered by the offline rules engine and responses say so
    # (`simulated: true`). Set it to false to skip unconfigured providers instead.
    simulate_missing_providers: bool = True

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    groq_api_key: str = ""

    model_openai: str = "gpt-4o-mini"
    model_anthropic: str = "claude-3-5-haiku-20241022"
    model_gemini: str = "gemini/gemini-1.5-flash"
    model_groq: str = "groq/llama-3.3-70b-versatile"

    # Task-based routing chains (first healthy provider wins)
    routing_chains: Dict[str, List[str]] = Field(default_factory=lambda: {
        "product_analysis": ["openai", "anthropic", "gemini", "mock"],
        "sentiment_audit": ["anthropic", "openai", "gemini", "mock"],
        "price_check": ["gemini", "openai", "mock"],
        "chat": ["openai", "gemini", "anthropic", "mock"],
        "default": ["openai", "anthropic", "gemini", "mock"],
    })

    @property
    def provider_models(self) -> Dict[str, str]:
        return {
            "openai": self.model_openai,
            "anthropic": self.model_anthropic,
            "gemini": self.model_gemini,
            "groq": self.model_groq,
            "mock": "shopsplain-rules-v1",
        }

    def api_key_for(self, provider: str) -> str:
        return {
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "gemini": self.gemini_api_key,
            "groq": self.groq_api_key,
        }.get(provider, "")


settings = GatewaySettings()
