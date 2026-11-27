from typing import Dict, List, Optional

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

    # Free-to-run guards (see gateway/budget.py).
    # Identical verdicts and first questions are served from cache for this long.
    cache_ttl_seconds: int = 86400
    # Live LLM calls allowed per provider per UTC day before it is skipped until
    # tomorrow. Set a little under each free tier. JSON in the environment, e.g.
    # DAILY_REQUEST_LIMITS='{"gemini": 200, "groq": 900}'. 0 or missing = no cap.
    daily_request_limits: Dict[str, int] = Field(
        default_factory=lambda: {"openai": 50, "anthropic": 50, "gemini": 200, "groq": 900})
    # Providers that bill per call. They are only called when they have a daily cap
    # and the shared (Redis) counter can be read and written; otherwise they are
    # skipped, so a Redis outage or a restart can never lift the cap.
    paid_providers: List[str] = Field(default_factory=lambda: ["openai", "anthropic"])

    # Public deployments: when ADMIN_TOKEN is set, operator actions (fault injection,
    # breaker resets, health probes) need the header `X-Admin-Token: <token>`.
    admin_token: str = ""
    # Per-client limit on analysis/chat requests (0 = off), counted per IP per window.
    rate_limit_requests: int = 30
    rate_limit_window_seconds: int = 600
    # How the client address is found behind a proxy. The last N entries of
    # X-Forwarded-For were added by proxies we trust; the client is the entry before
    # them (counted from the right, so a client can't spoof it by sending its own
    # header). Or name a header the host sets itself, e.g. CLIENT_IP_HEADER=cf-connecting-ip.
    trusted_proxy_hops: int = 1
    client_ip_header: str = ""
    # Browser origins allowed to call the API ("*" for any). On a public deployment,
    # set this to the gateway's own URL so other sites can't use visitors' browsers.
    cors_origins: List[str] = Field(default_factory=lambda: ["*"])
    # Request size limits (characters). Longer text is cut, so one call can't be huge.
    max_text_chars: int = 2000
    max_description_chars: int = 3000
    max_list_items: int = 12
    max_chat_messages: int = 12
    # Reuse the /api/providers/status response for this long (saves Redis commands).
    status_cache_seconds: float = 2.0

    # Chaos endpoints let anyone who can reach the gateway break it on purpose.
    # Great for demos; switch off (ENABLE_CHAOS=false) anywhere real users depend on it.
    enable_chaos: bool = True

    # Providers without an API key are either simulated by the offline rules engine
    # (responses say `simulated: true`) or skipped. Leave unset for "auto": simulate
    # only when no provider has a key (demo mode); as soon as one key is set, keyless
    # providers are skipped so real traffic reaches the configured ones.
    simulate_missing_providers: Optional[bool] = None

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    groq_api_key: str = ""

    model_openai: str = "gpt-4o-mini"
    model_anthropic: str = "claude-haiku-5-5"
    model_gemini: str = "gemini/gemini-3.1-flash-lite"
    model_groq: str = "groq/openai/gpt-oss-20b"

    # Task-based routing chains (first healthy provider wins)
    routing_chains: Dict[str, List[str]] = Field(default_factory=lambda: {
        "product_analysis": ["openai", "anthropic", "gemini", "groq", "mock"],
        "sentiment_audit": ["anthropic", "openai", "gemini", "groq", "mock"],
        "price_check": ["gemini", "groq", "openai", "mock"],
        "chat": ["openai", "gemini", "groq", "anthropic", "mock"],
        "default": ["openai", "anthropic", "gemini", "groq", "mock"],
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

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in ("production", "prod")

    @property
    def simulation_enabled(self) -> bool:
        if self.simulate_missing_providers is not None:
            return self.simulate_missing_providers
        return not any(self.api_key_for(p) for p in ("openai", "anthropic", "gemini", "groq"))

    def api_key_for(self, provider: str) -> str:
        return {
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "gemini": self.gemini_api_key,
            "groq": self.groq_api_key,
        }.get(provider, "")


settings = GatewaySettings()
