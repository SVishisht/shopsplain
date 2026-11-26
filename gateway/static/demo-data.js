/* Demo products for the landing page and dashboard.
   `offline` is a snapshot of gateway/rules_engine.py output, used only when the page
   can't reach a gateway (e.g. opened as a file). Live pages always ask the API. */
window.SHOPSPLAIN_DEMO = [
 {
  "key": "headphones",
  "label": "Sony headphones",
  "product": {
   "title": "Sony WH-1000XM5 Wireless Noise Canceling Headphones",
   "price": 298.0,
   "original_price": 399.99,
   "rating": 4.6,
   "review_count": 8920,
   "seller": "Amazon.com",
   "features": [
    "Industry-leading noise cancellation",
    "30-hour battery life"
   ],
   "reviews": [
    {
     "rating": 5,
     "title": "Flights are silent",
     "content": "Wore them on a 14 hour flight and the cabin noise vanished.",
     "verified_purchase": true
    },
    {
     "rating": 4,
     "title": "Great but bulky",
     "content": "Sound is excellent. The case is bigger than the XM4 case.",
     "verified_purchase": true
    },
    {
     "rating": 3,
     "title": "Hinge doesn't fold",
     "content": "Great sound but the hinge doesn't fold flat into a small case.",
     "verified_purchase": true
    }
   ]
  },
  "offline": {
   "nerd_note": "Um, actually, 4.6★ across 8,920 reviews is very hard to fake. I tried to find a catch.",
   "verdict": "Strong Buy",
   "score": 89,
   "summary": "Sony WH-1000XM5 Wireless Noise Canceling Headphones is well reviewed and worth the money. The current price is a real discount.",
   "pros": [
    "Rated 4.6/5 across 8,920 reviews",
    "Priced well below its usual list price",
    "Industry-leading noise cancellation",
    "30-hour battery life"
   ],
   "cons": [
    "Buyers report: Hinge doesn't fold"
   ],
   "deal_assessment": "Great Deal",
   "fake_review_risk": "Low Risk",
   "fake_review_rationale": "The 3 sampled reviews are mostly verified, specific and varied in rating, which is what organic feedback usually looks like.",
   "price_analysis": "$298.00 is 25% below the listed $399.99, a genuine saving if the list price is the usual one.",
   "better_alternatives": []
  }
 },
 {
  "key": "kindle",
  "label": "Kindle",
  "product": {
   "title": "Kindle Paperwhite 16 GB (2024)",
   "price": 169.99,
   "original_price": 159.99,
   "rating": 4.7,
   "review_count": 41200,
   "seller": "Amazon.com",
   "features": [
    "7-inch glare-free display",
    "Battery lasts up to 12 weeks",
    "Waterproof (IPX8)"
   ],
   "reviews": [
    {
     "rating": 5,
     "title": "Reads like paper",
     "content": "Night reading with warm light is easy on the eyes, and the battery lasts weeks.",
     "verified_purchase": true
    },
    {
     "rating": 4,
     "title": "Ads on lock screen",
     "content": "Love it, but the base model shows ads unless you pay to remove them.",
     "verified_purchase": true
    },
    {
     "rating": 2,
     "title": "Screen cracked in a month",
     "content": "Screen cracked inside the case after a month of normal use.",
     "verified_purchase": true
    }
   ]
  },
  "offline": {
   "nerd_note": "Um, actually, it costs more than its own list price. That's the opposite of a sale.",
   "verdict": "Consider",
   "score": 70,
   "summary": "Kindle Paperwhite 16 GB (2024) is a reasonable buy with a few things to check first. It's priced above its reference price.",
   "pros": [
    "Rated 4.7/5 across 41,200 reviews",
    "7-inch glare-free display",
    "Battery lasts up to 12 weeks",
    "Waterproof (IPX8)"
   ],
   "cons": [
    "Buyers report: Screen cracked in a month",
    "Costs more than the listed reference price"
   ],
   "deal_assessment": "Overpriced",
   "fake_review_risk": "Low Risk",
   "fake_review_rationale": "The 3 sampled reviews are mostly verified, specific and varied in rating, which is what organic feedback usually looks like.",
   "price_analysis": "$169.99 is above the listed price of $159.99. Wait, or check another seller.",
   "better_alternatives": []
  }
 },
 {
  "key": "earbuds",
  "label": "Mystery earbuds",
  "product": {
   "title": "Pro Max Wireless Earbuds 2026 Edition",
   "price": 19.99,
   "original_price": 149.99,
   "rating": 4.9,
   "review_count": 31,
   "seller": "BestDealz Global",
   "reviews": [
    {
     "rating": 5,
     "title": "Amazing product",
     "content": "Best product ever, highly recommend!",
     "verified_purchase": false
    },
    {
     "rating": 5,
     "title": "Love it",
     "content": "Best product ever, must buy",
     "verified_purchase": false
    },
    {
     "rating": 5,
     "title": "5 stars",
     "content": "I received this product free in exchange for my honest review.",
     "verified_purchase": false
    },
    {
     "rating": 1,
     "title": "Stopped working",
     "content": "Stopped working after two days, left ear died.",
     "verified_purchase": true
    }
   ]
  },
  "offline": {
   "nerd_note": "Um, actually, '87% off' only means something if anyone ever paid $149.99.",
   "verdict": "Do Not Buy",
   "score": 28,
   "summary": "Skip Pro Max Wireless Earbuds 2026 Edition for now. The discount is too deep to trust. Some of the reviews look manufactured.",
   "pros": [],
   "cons": [
    "Buyers report: Stopped working",
    "Only 31 reviews, so the rating could still move a lot",
    "Discount is deep enough to question where the stock comes from"
   ],
   "deal_assessment": "Suspiciously Cheap / Potential Counterfeit",
   "fake_review_risk": "High Risk - Suspicious Patterns",
   "fake_review_rationale": "Signals found: 3 of 4 sampled reviews are not from verified purchases; 1 review(s) mention getting the product free or discounted for a review; several reviews lean on generic hype phrases instead of specifics; 2 five-star reviews are only a few words long; ratings are polarised between 5 and 1 stars with nothing in between; a 4.9★ average from only 31 reviews is unusually perfect.",
   "price_analysis": "$19.99 is 87% below the listed $149.99. Discounts that deep often mean grey-market or counterfeit stock; check that BestDealz Global is an authorised seller.",
   "better_alternatives": []
  }
 }
];
