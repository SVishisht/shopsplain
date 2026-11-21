import json
import logging
from typing import Dict, Any, List
from gateway.schemas import (
    ProductData,
    ProductAnalysisResponse,
    BuyVerdict,
    DealAssessment,
    FakeReviewRisk,
    ChatMessage,
    ChatResponse
)
from gateway.router import SelfHealingRouter
from gateway import rules_engine
from gateway.rules_engine import PRODUCT_MARKER

logger = logging.getLogger("shopsplain.shopping_service")


class ShoppingAssistantService:
    def __init__(self, router: SelfHealingRouter):
        self.router = router

    async def analyze_product(self, product: ProductData) -> ProductAnalysisResponse:
        """
        Executes end-to-end shopping analysis: verdict, deal rating, fake review risk, alternatives.
        Uses self-healing gateway routing across LLM providers.
        """
        prompt = self._construct_analysis_prompt(product)
        messages = [
            {
                "role": "system",
                "content": (
                    "You are ShopSplain, an elite consumer advocate and e-commerce shopping analyst. "
                    "Your role is to protect consumers from bad purchases, fake reviews, misleading marketing, "
                    "and inflated prices. Provide objective, razor-sharp product breakdowns. "
                    "You must output valid JSON only."
                )
            },
            {
                "role": "user",
                "content": prompt
            }
        ]

        gateway_result = await self.router.execute_request(
            task="product_analysis",
            messages=messages,
            temperature=0.2,
            response_format={"type": "json_object"}
        )

        raw_content = gateway_result["content"]
        parsed_data = self._parse_json_safe(raw_content)
        if not parsed_data.get("verdict"):
            # The model answered but not with usable JSON: fall back to the rules engine
            # rather than inventing a neutral verdict, and say so.
            logger.warning("Unparseable analysis from %s; using rules engine", gateway_result["provider_used"])
            parsed_data = rules_engine.analyze(json.loads(self._product_json(product)))
            gateway_result["simulated"] = True

        return ProductAnalysisResponse(
            verdict=self._map_verdict(parsed_data.get("verdict")),
            score=max(0, min(100, int(parsed_data.get("score", 50) or 50))),
            summary=parsed_data.get("summary", "Analysis completed."),
            pros=parsed_data.get("pros", []),
            cons=parsed_data.get("cons", []),
            deal_assessment=self._map_deal(parsed_data.get("deal_assessment")),
            fake_review_risk=self._map_fake_risk(parsed_data.get("fake_review_risk")),
            fake_review_rationale=parsed_data.get("fake_review_rationale", "Normal customer review distribution."),
            price_analysis=parsed_data.get("price_analysis", "Price aligned with current market conditions."),
            better_alternatives=parsed_data.get("better_alternatives", []),
            provider_used=gateway_result["provider_used"],
            model_used=gateway_result["model_used"],
            latency_ms=gateway_result["latency_ms"],
            failover_occurred=gateway_result["failover_occurred"],
            failover_history=gateway_result["failover_history"],
            circuit_breaker_states=gateway_result.get("circuit_breaker_states", {}),
            simulated=gateway_result.get("simulated", False)
        )

    async def chat_about_product(
        self,
        messages: List[ChatMessage],
        product: ProductData = None
    ) -> ChatResponse:
        """
        Handles interactive conversational Q&A about a specific product.
        """
        sys_prompt = (
            "You are ShopSplain, a helpful shopping assistant. Answer in two or three plain "
            "sentences, be honest about weaknesses, and never invent specifications."
        )
        if product:
            sys_prompt += (
                f"\nContext: User is currently viewing: '{product.title}', priced at {product.currency or '$'}{product.price}. "
                f"Rating: {product.rating or 'N/A'}/5 from {product.review_count or 0} reviews. "
                f"Features: {', '.join(product.features[:5])}."
                f"\n{PRODUCT_MARKER} {self._product_json(product)}"
            )

        payload_messages = [{"role": "system", "content": sys_prompt}]
        for m in messages:
            payload_messages.append({"role": m.role, "content": m.content})

        gateway_result = await self.router.execute_request(
            task="chat",
            messages=payload_messages,
            temperature=0.4
        )

        return ChatResponse(
            reply=gateway_result["content"],
            provider_used=gateway_result["provider_used"],
            model_used=gateway_result.get("model_used", "unknown"),
            latency_ms=gateway_result["latency_ms"],
            failover_occurred=gateway_result["failover_occurred"],
            failover_history=gateway_result["failover_history"],
            simulated=gateway_result.get("simulated", False)
        )

    def _construct_analysis_prompt(self, p: ProductData) -> str:
        reviews_snippet = "\n".join([
            f"- [{r.rating}★] {r.title}: {r.content[:150]} (Verified: {r.verified_purchase})"
            for r in p.reviews[:6]
        ]) or "No individual reviews provided; assess based on specifications and market context."

        features_snippet = "\n".join([f"- {f}" for f in p.features[:8]]) or "No explicit feature list provided."

        return f"""
Please analyze this product and return a JSON object with this exact structure:
{{
  "verdict": "Strong Buy" | "Consider" | "Caution" | "Do Not Buy",
  "score": 0-100,
  "summary": "1-2 sentences summarizing value proposition and recommendation",
  "pros": ["string", "string", "string"],
  "cons": ["string", "string"],
  "deal_assessment": "Great Deal" | "Fair Price" | "Overpriced" | "Suspiciously Cheap / Potential Counterfeit",
  "fake_review_risk": "Low Risk" | "Moderate Risk" | "High Risk - Suspicious Patterns",
  "fake_review_rationale": "Detailed reason checking review distribution, generic buzzwords, or verified ratio",
  "price_analysis": "Assessment of current price vs value delivered",
  "better_alternatives": ["Name or brand of alternative 1", "Alternative 2"]
}}

PRODUCT DETAILS:
Title: {p.title}
Current Price: {p.currency or '$'}{p.price} (Original: {p.currency or '$'}{p.original_price or 'N/A'})
Rating: {p.rating or 'N/A'} (out of 5, {p.review_count or 0} reviews)
Seller: {p.seller or 'Unknown'}
URL: {p.url or 'N/A'}
Features:
{features_snippet}
Sample Reviews / Feedback:
{reviews_snippet}

{PRODUCT_MARKER} {self._product_json(p)}
"""

    @staticmethod
    def _product_json(p: ProductData) -> str:
        data = p.model_dump(exclude_none=True)
        data["reviews"] = data.get("reviews", [])[:12]
        data["features"] = data.get("features", [])[:10]
        return json.dumps(data, ensure_ascii=False)

    def _parse_json_safe(self, text: str) -> Dict[str, Any]:
        try:
            # Strip markdown json codeblock ticks if present
            clean = text.strip()
            if clean.startswith("```json"):
                clean = clean[7:]
            elif clean.startswith("```"):
                clean = clean[3:]
            if clean.endswith("```"):
                clean = clean[:-3]
            return json.loads(clean.strip())
        except Exception:
            return {}

    def _map_verdict(self, val: Any) -> BuyVerdict:
        mapping = {
            "Strong Buy": BuyVerdict.STRONG_BUY,
            "Consider": BuyVerdict.CONSIDER,
            "Caution": BuyVerdict.CAUTION,
            "Do Not Buy": BuyVerdict.DO_NOT_BUY
        }
        return mapping.get(val, BuyVerdict.CONSIDER)

    def _map_deal(self, val: Any) -> DealAssessment:
        mapping = {
            "Great Deal": DealAssessment.GREAT_DEAL,
            "Fair Price": DealAssessment.FAIR_PRICE,
            "Overpriced": DealAssessment.OVERPRICED,
            "Suspiciously Cheap / Potential Counterfeit": DealAssessment.SUSPICIOUS_PRICE
        }
        return mapping.get(val, DealAssessment.FAIR_PRICE)

    def _map_fake_risk(self, val: Any) -> FakeReviewRisk:
        mapping = {
            "Low Risk": FakeReviewRisk.LOW,
            "Moderate Risk": FakeReviewRisk.MEDIUM,
            "High Risk - Suspicious Patterns": FakeReviewRisk.HIGH
        }
        return mapping.get(val, FakeReviewRisk.LOW)
