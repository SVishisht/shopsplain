"""
Offline rules engine: ShopSplain's last line of defence.

Every routing chain ends with the `mock` provider. Instead of returning a canned
answer, it runs a transparent, deterministic analysis of the product the user is
looking at: rating confidence, discount sanity, and fake-review signals. It is also
what answers for providers that have no API key configured (responses are then
flagged `simulated: true`).

The product reaches this module as a JSON block embedded in the prompt
(see ShoppingAssistantService), so the same prompt works for real LLMs too.
"""

import json
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

PRODUCT_MARKER = "PRODUCT_JSON:"

INCENTIVE_PHRASES = (
    "in exchange for", "received this product", "free product", "discount in exchange",
    "received it free", "honest review", "complimentary", "sent me this",
)
HYPE_PHRASES = (
    "best product ever", "must buy", "life changing", "game changer", "amazing product",
    "highly recommend", "five stars", "5 stars", "love it", "perfect product", "buy it now",
)
DEFECT_WORDS = (
    "broke", "broken", "stopped working", "defective", "returned", "refund", "fake",
    "counterfeit", "died", "cracked", "overheat", "doesn't work", "does not work", "scam",
)


# --------------------------------------------------------------------------- parsing

def extract_product(text: str) -> Optional[Dict[str, Any]]:
    """Find the PRODUCT_JSON block in a prompt and parse it."""
    idx = text.find(PRODUCT_MARKER)
    if idx == -1:
        return None
    start = text.find("{", idx)
    if start == -1:
        return None
    depth = 0
    for pos in range(start, len(text)):
        ch = text[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:pos + 1])
                except json.JSONDecodeError:
                    return None
    return None


def _num(value: Any) -> Optional[float]:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _money(value: Optional[float], currency: str) -> str:
    symbol = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "JPY": "¥"}.get((currency or "USD").upper(), "")
    if value is None:
        return "an unknown price"
    if symbol:
        return f"{symbol}{value:,.2f}"
    return f"{value:,.2f} {currency}"


def _clip(text: str, limit: int = 90) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# --------------------------------------------------------------------------- signals

def review_signals(product: Dict[str, Any]) -> Tuple[int, List[str]]:
    """Return (risk_points, human-readable findings) for the sample reviews."""
    reviews = product.get("reviews") or []
    rating = _num(product.get("rating"))
    count = int(_num(product.get("review_count")) or 0)
    points = 0
    findings: List[str] = []

    if reviews:
        unverified = [r for r in reviews if not r.get("verified_purchase")]
        share = len(unverified) / len(reviews)
        if share >= 0.5:
            points += 2
            findings.append(f"{len(unverified)} of {len(reviews)} sampled reviews are not from verified purchases")
        elif share >= 0.25:
            points += 1
            findings.append(f"{len(unverified)} of {len(reviews)} sampled reviews are unverified")

        bodies = [((r.get("title") or "") + " " + (r.get("content") or "")).lower() for r in reviews]
        incentivised = sum(1 for b in bodies if any(p in b for p in INCENTIVE_PHRASES))
        if incentivised:
            points += 2
            findings.append(f"{incentivised} review{' mentions' if incentivised == 1 else 's mention'} getting the product free or discounted for a review")

        hype = sum(1 for b in bodies if any(p in b for p in HYPE_PHRASES))
        if hype >= 2 and hype / len(reviews) >= 0.4:
            points += 1
            findings.append("several reviews lean on generic hype phrases instead of specifics")

        openings = Counter(re.sub(r"[^a-z ]", "", (r.get("content") or "").lower())[:40] for r in reviews)
        dupes = sum(n for text, n in openings.items() if text and n > 1)
        if dupes:
            points += 2
            findings.append(f"{dupes} reviews open with near-identical wording")

        short_fives = sum(1 for r in reviews if (_num(r.get("rating")) or 0) >= 5 and len(r.get("content") or "") < 40)
        if short_fives >= 2:
            points += 1
            findings.append(f"{short_fives} five-star reviews are only a few words long")

        stars = [_num(r.get("rating")) for r in reviews if _num(r.get("rating")) is not None]
        if len(stars) >= 4 and all(s >= 5 or s <= 1 for s in stars) and any(s <= 1 for s in stars):
            points += 1
            findings.append("ratings are polarised between 5 and 1 stars with nothing in between")

    if rating is not None and rating >= 4.8 and 0 < count < 50:
        points += 1
        findings.append(f"a {rating:.1f}★ average from only {count} reviews is unusually perfect")

    return points, findings


def deal_signal(product: Dict[str, Any]) -> Tuple[str, str]:
    """Return (deal_assessment, plain-language price analysis)."""
    price = _num(product.get("price"))
    original = _num(product.get("original_price"))
    currency = product.get("currency") or "USD"
    seller = (product.get("seller") or "").strip()

    if price is None:
        return "Fair Price", "No price was found on the page, so the deal can't be judged."
    if original and original > 0:
        discount = (original - price) / original
        if discount >= 0.7:
            return ("Suspiciously Cheap / Potential Counterfeit",
                    f"{_money(price, currency)} is {discount:.0%} below the listed {_money(original, currency)}. "
                    f"Discounts that deep often mean grey-market or counterfeit stock"
                    + (f"; check that {seller} is an authorised seller." if seller else "."))
        if discount >= 0.15:
            return ("Great Deal",
                    f"{_money(price, currency)} is {discount:.0%} below the listed {_money(original, currency)}, "
                    f"a genuine saving if the list price is the usual one.")
        if discount < -0.02:
            return ("Overpriced",
                    f"{_money(price, currency)} is above the listed price of {_money(original, currency)}. "
                    f"Wait, or check another seller.")
        return ("Fair Price",
                f"{_money(price, currency)} is close to the listed {_money(original, currency)}; no real discount.")
    return ("Fair Price",
            f"Listed at {_money(price, currency)} with no reference price on the page, so there's no sign of a markup or a deal.")


# --------------------------------------------------------------------------- analysis

def analyze(product: Dict[str, Any]) -> Dict[str, Any]:
    title = product.get("title") or "This product"
    rating = _num(product.get("rating"))
    count = int(_num(product.get("review_count")) or 0)
    reviews = product.get("reviews") or []
    features = [f for f in (product.get("features") or []) if f]

    risk_points, findings = review_signals(product)
    if risk_points >= 4:
        fake_risk = "High Risk - Suspicious Patterns"
    elif risk_points >= 2:
        fake_risk = "Moderate Risk"
    else:
        fake_risk = "Low Risk"

    deal, price_analysis = deal_signal(product)

    score = 50.0 if rating is None else rating / 5 * 70
    score += min(12.0, 3 * math.log10(count + 1))
    score += {"Great Deal": 8, "Fair Price": 2, "Overpriced": -10}.get(deal, -20)
    score += {"Low Risk": 5, "Moderate Risk": -8}.get(fake_risk, -22)

    complaints = []
    for r in reviews:
        body = ((r.get("title") or "") + " " + (r.get("content") or "")).lower()
        if (_num(r.get("rating")) or 5) <= 3 or any(w in body for w in DEFECT_WORDS):
            complaints.append(r)
    defect_hits = sum(1 for r in complaints
                      if any(w in ((r.get("content") or "").lower()) for w in DEFECT_WORDS))
    score -= min(10, 3 * defect_hits)
    score = int(max(0, min(100, round(score))))

    if score >= 80:
        verdict = "Strong Buy"
    elif score >= 62:
        verdict = "Consider"
    elif score >= 40:
        verdict = "Caution"
    else:
        verdict = "Do Not Buy"
    if fake_risk.startswith("High") and verdict in ("Strong Buy", "Consider"):
        verdict = "Caution"

    pros: List[str] = []
    if rating is not None and rating >= 4.3 and count >= 100:
        pros.append(f"Rated {rating:.1f}/5 across {count:,} reviews")
    if deal == "Great Deal":
        pros.append("Priced well below its usual list price")
    pros.extend(_clip(f, 80) for f in features[:3])

    cons: List[str] = []
    for r in complaints[:2]:
        label = _clip(r.get("title") or r.get("content") or "", 70)
        if label:
            cons.append(f"Buyers report: {label}")
    if count and count < 50:
        cons.append(f"Only {count} reviews, so the rating could still move a lot")
    if deal == "Overpriced":
        cons.append("Costs more than the listed reference price")
    if deal.startswith("Suspiciously"):
        cons.append("Discount is deep enough to question where the stock comes from")
    if fake_risk != "Low Risk":
        cons.append("Some reviews look unreliable; weigh the verified ones")
    if not cons:
        cons.append("No recurring complaints in the reviews provided")

    if findings:
        rationale = "Signals found: " + "; ".join(findings) + "."
    elif reviews:
        rationale = (f"The {len(reviews)} sampled reviews are mostly verified, specific and varied in rating, "
                     f"which is what organic feedback usually looks like.")
    else:
        rationale = "No individual reviews were available, so this rests on the overall rating alone."

    short_title = _clip(title, 60)
    lead = {
        "Strong Buy": f"{short_title} is well reviewed and worth the money.",
        "Consider": f"{short_title} is a reasonable buy with a few things to check first.",
        "Caution": f"Be careful with {short_title}.",
        "Do Not Buy": f"Skip {short_title} for now.",
    }[verdict]
    reason = {
        "Great Deal": "The current price is a real discount.",
        "Overpriced": "It's priced above its reference price.",
        "Suspiciously Cheap / Potential Counterfeit": "The discount is too deep to trust.",
    }.get(deal, "")
    if fake_risk != "Low Risk":
        reason = (reason + " Some of the reviews look manufactured.").strip()
    summary = f"{lead} {reason}".strip()

    return {
        "nerd_note": nerd_note(product, deal, fake_risk, findings, rating, count),
        "verdict": verdict,
        "score": score,
        "summary": summary,
        "pros": pros[:4],
        "cons": cons[:3],
        "deal_assessment": deal,
        "fake_review_risk": fake_risk,
        "fake_review_rationale": rationale,
        "price_analysis": price_analysis,
        "better_alternatives": [],
    }


def nerd_note(product: Dict[str, Any], deal: str, fake_risk: str, findings: List[str],
              rating: Optional[float], count: int) -> str:
    """One 'um, actually' line about the most interesting fact on the listing.

    Every line is built from a fact the analysis actually found; nothing is invented.
    """
    price = _num(product.get("price"))
    original = _num(product.get("original_price"))
    joined = " ".join(findings)
    if deal.startswith("Suspiciously") and price and original:
        off = round((1 - price / original) * 100)
        return (f"Um, actually, '{off}% off' only means something if anyone ever paid "
                f"{_money(original, product.get('currency') or 'USD')}.")
    if "free or discounted" in joined:
        return "Um, actually, a review written in exchange for a free product is called an advertisement."
    if "near-identical wording" in joined:
        return "Um, actually, when several reviews open with the same words, that's not consensus, that's copy and paste."
    if "only a few words long" in joined:
        return "Um, actually, 'Love it!' is not a review. It's a mood."
    if rating is not None and rating >= 4.8 and 0 < count < 50:
        return f"Um, actually, {rating:.1f}★ from {count} reviews has a margin of error you could drive a truck through."
    if deal == "Overpriced":
        return "Um, actually, it costs more than its own list price. That's the opposite of a sale."
    if fake_risk == "Low Risk" and rating is not None and rating >= 4.3 and count >= 1000:
        return f"Um, actually, {rating:.1f}★ across {count:,} reviews is very hard to fake. I tried to find a catch."
    if deal == "Great Deal" and price and original:
        off = round((1 - price / original) * 100)
        return f"Um, actually, that's {off}% off, which is a real discount, assuming the list price was ever real."
    return "Um, actually, the 3-star reviews are usually the most honest ones. Read those first."


def chat_reply(product: Optional[Dict[str, Any]], question: str) -> str:
    """Offline chat answer in Splain's voice (see gateway/persona.py)."""
    from gateway.persona import voice
    return voice(_plain_chat_reply(product, question), seed=f"{(product or {}).get('title', '')}|{question}")


def _plain_chat_reply(product: Optional[Dict[str, Any]], question: str) -> str:
    q = (question or "").lower()
    if not product:
        return ("I can only be pedantic about a product you're actually looking at. Open a product page "
                "and ask me about its price, its reviews, or whether it's worth buying.")

    result = analyze(product)
    title = _clip(product.get("title") or "this product", 60)

    if any(w in q for w in ("price", "deal", "cheap", "expensive", "worth", "cost", "discount", "sale")):
        return f"{result['price_analysis']} Overall I'd rate {title} {result['score']}/100 ({result['verdict']})."
    if any(w in q for w in ("review", "fake", "trust", "real", "legit", "genuine", "rating")):
        lead = {
            "Low Risk": "These reviews look genuine.",
            "Moderate Risk": "Some of these reviews look off.",
        }.get(result["fake_review_risk"], "These reviews look manufactured.")
        # Two strongest signals, not the whole list: he is pedantic, not long-winded.
        points, found = review_signals(product)
        if found:
            more = len(found) - 2
            detail = "; ".join(found[:2]) + (f", plus {more} more sign{'s' if more > 1 else ''}" if more > 0 else "")
            return f"{lead} {detail[0].upper()}{detail[1:]}."
        return f"{lead} {result['fake_review_rationale']}"
    if any(w in q for w in ("alternative", "instead", "compare", "similar", "other option")):
        return ("I'm offline right now, so I can't look up other products, and I refuse to guess. "
                f"What I can say is that {title} scores {result['score']}/100: {result['summary']}")
    if any(w in q for w in ("problem", "issue", "complain", "con", "downside", "bad", "wrong", "break", "fail")):
        cons = [c.rstrip(".") + "." for c in result["cons"]]
        count = {1: "one thing", 2: "two things", 3: "three things"}.get(len(cons), f"{len(cons)} things")
        return f"Watch out for {count}. " + " ".join(cons)
    return f"{result['summary']} Score: {result['score']}/100. Ask me about the price or the reviews; I have notes."
