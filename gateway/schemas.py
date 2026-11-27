from typing import List, Literal, Optional, Dict, Any
from pydantic import BaseModel, Field, field_validator
from enum import Enum

from gateway.config import settings


# Input limits. Every field that reaches a prompt is cut to a fixed size, so no
# request can make an LLM call large (and expensive). Text is truncated, not
# rejected, because shop pages can be long and the extension shouldn't fail on them.
def _cut(value: Any, limit: int) -> Any:
    if isinstance(value, str) and len(value) > limit:
        return value[:limit]
    return value


SHORT_TEXT = 300  # titles, names, URLs, currency, dates


class CircuitState(str, Enum):
    CLOSED = "CLOSED"        # Normal operation: traffic flows through
    OPEN = "OPEN"            # Tripped: requests blocked / failover triggered
    HALF_OPEN = "HALF_OPEN"  # Testing recovery: limited canary probes allowed


class ProviderType(str, Enum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    GROQ = "groq"
    MOCK = "mock"


class RouteRuleTask(str, Enum):
    PRODUCT_ANALYSIS = "product_analysis"
    SENTIMENT_AUDIT = "sentiment_audit"
    PRICE_CHECK = "price_check"
    CHAT = "chat"
    DEFAULT = "default"


class ProductReview(BaseModel):
    author: Optional[str] = "Anonymous"
    rating: Optional[float] = 5.0
    title: Optional[str] = ""
    content: str
    verified_purchase: Optional[bool] = False
    date: Optional[str] = None

    @field_validator("author", "title", "date", mode="before")
    @classmethod
    def _short(cls, v):
        return _cut(v, SHORT_TEXT)

    @field_validator("content", mode="before")
    @classmethod
    def _content(cls, v):
        return _cut(v, settings.max_text_chars)


class ProductData(BaseModel):
    title: str = Field(..., description="Product name/title")
    price: Optional[float] = Field(None, description="Current price")
    currency: Optional[str] = Field("USD", description="Currency symbol or code")
    original_price: Optional[float] = Field(None, description="List/MSRP price if discounted")
    rating: Optional[float] = Field(None, description="Average rating out of 5")
    review_count: Optional[int] = Field(None, description="Total review count")
    seller: Optional[str] = Field(None, description="Merchant or seller name")
    url: Optional[str] = Field(None, description="Canonical product URL")
    category: Optional[str] = Field(None, description="Category or department")
    features: List[str] = Field(default_factory=list, description="Bullet point features")
    description: Optional[str] = Field(None, description="Full or excerpted product description")
    reviews: List[ProductReview] = Field(default_factory=list, description="Sample reviews for sentiment & fake review audit")

    @field_validator("title", "currency", "seller", "url", "category", mode="before")
    @classmethod
    def _short(cls, v):
        return _cut(v, SHORT_TEXT)

    @field_validator("description", mode="before")
    @classmethod
    def _description(cls, v):
        return _cut(v, settings.max_description_chars)

    @field_validator("features", mode="before")
    @classmethod
    def _features(cls, v):
        if isinstance(v, list):
            return [_cut(f, SHORT_TEXT) for f in v[:settings.max_list_items]]
        return v

    @field_validator("reviews", mode="before")
    @classmethod
    def _reviews(cls, v):
        return v[:settings.max_list_items] if isinstance(v, list) else v


class BuyVerdict(str, Enum):
    STRONG_BUY = "Strong Buy"
    CONSIDER = "Consider"
    CAUTION = "Caution"
    DO_NOT_BUY = "Do Not Buy"


class DealAssessment(str, Enum):
    GREAT_DEAL = "Great Deal"
    FAIR_PRICE = "Fair Price"
    OVERPRICED = "Overpriced"
    SUSPICIOUS_PRICE = "Suspiciously Cheap / Potential Counterfeit"


class FakeReviewRisk(str, Enum):
    LOW = "Low Risk"
    MEDIUM = "Moderate Risk"
    HIGH = "High Risk - Suspicious Patterns"


class ProductAnalysisResponse(BaseModel):
    verdict: BuyVerdict
    score: int = Field(..., ge=0, le=100, description="Overall recommendation score 0-100")
    summary: str = Field(..., description="Concise shopping summary")
    pros: List[str] = Field(default_factory=list)
    cons: List[str] = Field(default_factory=list)
    deal_assessment: DealAssessment
    fake_review_risk: FakeReviewRisk
    fake_review_rationale: str
    price_analysis: str
    better_alternatives: List[str] = Field(default_factory=list)
    
    # Gateway execution telemetry
    provider_used: str
    model_used: str
    latency_ms: float
    failover_occurred: bool = False
    failover_history: List[str] = Field(default_factory=list)
    circuit_breaker_states: Dict[str, str] = Field(default_factory=dict)
    simulated: bool = Field(False, description="True when the answer came from the offline rules engine, not a live LLM")
    cached: bool = Field(False, description="True when the answer was served from the answer cache (no LLM call)")
    nerd_note: str = Field("", description="One 'um, actually' line from Splain, the assistant, based on a fact in the analysis")


class ChatMessage(BaseModel):
    # Clients may not send "system" turns: those would override the assistant's instructions.
    role: Literal["user", "assistant"] = Field(..., description="'user' or 'assistant'")
    content: str

    @field_validator("content", mode="before")
    @classmethod
    def _content(cls, v):
        return _cut(v, settings.max_text_chars)


class ChatRequest(BaseModel):
    messages: List[ChatMessage]
    product_context: Optional[ProductData] = None
    task: RouteRuleTask = RouteRuleTask.CHAT

    @field_validator("messages", mode="before")
    @classmethod
    def _recent_only(cls, v):
        # Long chats keep only the latest turns.
        return v[-settings.max_chat_messages:] if isinstance(v, list) else v


class ChatResponse(BaseModel):
    reply: str
    provider_used: str
    model_used: str = "unknown"
    latency_ms: float
    failover_occurred: bool = False
    failover_history: List[str] = Field(default_factory=list)
    simulated: bool = Field(False, description="True when the answer came from the offline rules engine, not a live LLM")
    cached: bool = Field(False, description="True when the answer was served from the answer cache (no LLM call)")


class ChaosFaultConfig(BaseModel):
    provider: Optional[str] = Field(None, description="Specific provider to target (or 'all')")
    fault_type: str = Field(..., description="'error', 'latency', 'rate_limit', 'timeout', or 'force_open'")
    latency_seconds: Optional[float] = Field(0.0, description="Delay duration if fault_type == 'latency'")
    error_code: Optional[int] = Field(500, description="HTTP status code to simulate")
    probability: float = Field(1.0, ge=0.0, le=1.0, description="Fault injection probability")
    active: bool = True


class CircuitBreakerStatus(BaseModel):
    provider: str
    state: CircuitState
    failure_count: int
    success_count: int
    threshold: int
    cooldown_seconds: float
    success_threshold: int = 2
    half_open_inflight: int = 0
    half_open_max_calls: int = 1
    time_until_half_open: Optional[float] = None
    last_failure_time: Optional[float] = None
    last_state_change: Optional[float] = None
    storage: str = "memory"


class BreakerEvent(BaseModel):
    id: str
    provider: Optional[str] = None
    from_state: Optional[str] = None
    to_state: Optional[str] = None
    reason: Optional[str] = None
    ts: float


class GatewayStatusResponse(BaseModel):
    gateway_version: str = "1.1.0"
    circuit_breakers: Dict[str, CircuitBreakerStatus]
    active_routing_rules: Dict[str, List[str]]
    chaos_active: bool
    active_faults: List[ChaosFaultConfig]
    providers_live: Dict[str, bool] = Field(default_factory=dict, description="Whether each provider has an API key (live) or is simulated")
    providers_available: Dict[str, bool] = Field(default_factory=dict, description="Whether the router will use each provider; false means it is skipped (no key, simulation off)")
    redis_connected: bool = False
    chaos_enabled: bool = True
    operator_locked: bool = False
    quota_today: Dict[str, Dict[str, Optional[int]]] = Field(default_factory=dict, description="Live LLM calls used today and the daily cap, per provider")
