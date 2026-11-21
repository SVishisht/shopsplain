/**
 * ShopSplain Universal Product Data Extractor & Normalizer
 * Automatically detects and standardizes product metadata across:
 * - Amazon, Walmart, eBay, Best Buy, Target, Shopify stores
 * - Schema.org JSON-LD microdata, OpenGraph & Microformats
 */

(function () {

  function extractProductData() {
    const data = {
      title: "",
      price: null,
      currency: "USD",
      original_price: null,
      rating: null,
      review_count: null,
      seller: "",
      url: window.location.href,
      features: [],
      description: "",
      reviews: []
    };

    // 1. Check Schema.org JSON-LD scripts
    const jsonLdScripts = document.querySelectorAll('script[type="application/ld+json"]');
    for (const script of jsonLdScripts) {
      try {
        const parsed = JSON.parse(script.textContent.trim());
        const productObj = findProductInJsonLd(parsed);
        if (productObj) {
          if (productObj.name) data.title = productObj.name;
          if (productObj.description) data.description = productObj.description;
          if (Array.isArray(productObj.additionalProperty)) {
            data.features = productObj.additionalProperty
              .filter((p) => p && p.value && /feature/i.test(p.name || "")).map((p) => String(p.value)).slice(0, 10);
          }
          if (productObj.brand && productObj.brand.name) data.seller = productObj.brand.name;

          // Offers / Price
          const offers = Array.isArray(productObj.offers) ? productObj.offers[0] : productObj.offers;
          if (offers) {
            if (offers.price) data.price = parseFloat(offers.price);
            if (offers.priceCurrency) data.currency = offers.priceCurrency;
            const listPrice = offers.priceSpecification && [].concat(offers.priceSpecification)
              .find((p) => /ListPrice|StrikethroughPrice/i.test(p.priceType || ""));
            if (listPrice && listPrice.price) data.original_price = parseFloat(listPrice.price);
          }

          // Rating
          if (productObj.aggregateRating) {
            if (productObj.aggregateRating.ratingValue) {
              data.rating = parseFloat(productObj.aggregateRating.ratingValue);
            }
            if (productObj.aggregateRating.reviewCount) {
              data.review_count = parseInt(productObj.aggregateRating.reviewCount, 10);
            }
          }

          // Reviews
          if (productObj.review && Array.isArray(productObj.review)) {
            data.reviews = productObj.review.slice(0, 10).map(r => ({
              author: r.author ? (r.author.name || "Customer") : "Customer",
              rating: r.reviewRating ? parseFloat(r.reviewRating.ratingValue || 5) : 5,
              title: r.headline || r.name || "",
              content: r.reviewBody || "",
              // schema.org has no "verified purchase" field; honour a shop's hint if present.
              verified_purchase: typeof r.verifiedPurchase === "boolean" ? r.verifiedPurchase : true
            }));
          }
        }
      } catch (e) {
        // Continue searching
      }
    }

    // 2. Platform-Specific DOM Selectors Fallback / Augmentation
    const hostname = window.location.hostname;

    // --- AMAZON ---
    if (hostname.includes("amazon.")) {
      const titleElem = document.getElementById("productTitle");
      if (titleElem) data.title = titleElem.innerText.trim();

      const priceWhole = document.querySelector(".a-price .a-price-whole");
      const priceFraction = document.querySelector(".a-price .a-price-fraction");
      const priceOffscreen = document.querySelector(".a-price .a-offscreen") || document.getElementById("priceblock_ourprice");

      if (priceOffscreen) {
        const parsed = parsePriceString(priceOffscreen.innerText);
        if (parsed.val) {
          data.price = parsed.val;
          data.currency = parsed.currency;
        }
      } else if (priceWhole) {
        const whole = priceWhole.innerText.replace(/[^0-9]/g, "");
        const frac = priceFraction ? priceFraction.innerText.replace(/[^0-9]/g, "") : "00";
        data.price = parseFloat(`${whole}.${frac}`);
      }

      const ratingElem = document.querySelector("#acrPopover");
      if (ratingElem) {
        const match = ratingElem.title.match(/([0-9.]+)\s+out of/);
        if (match) data.rating = parseFloat(match[1]);
      }
      const countElem = document.getElementById("acrCustomerReviewText");
      if (countElem) {
        const match = countElem.innerText.replace(/,/g, "").match(/([0-9]+)/);
        if (match) data.review_count = parseInt(match[1], 10);
      }

      const bulletElems = document.querySelectorAll("#feature-bullets li span.a-list-item");
      bulletElems.forEach(el => {
        const text = el.innerText.trim();
        if (text && !text.toLowerCase().includes("make sure this fits")) {
          data.features.push(text);
        }
      });

      const reviewCards = document.querySelectorAll(".review");
      if (reviewCards.length > 0) {
        data.reviews = [];
        reviewCards.forEach((rc, idx) => {
          if (idx >= 6) return;
          const rTitle = rc.querySelector(".review-title span, [data-hook='review-title']")?.innerText.trim() || "";
          const rContent = rc.querySelector(".review-text span, [data-hook='review-body']")?.innerText.trim() || "";
          const rRatingText = rc.querySelector(".review-rating span, [data-hook='review-star-rating']")?.innerText || "5.0";
          const rRatingMatch = rRatingText.match(/([0-9.]+)/);
          const rVerified = !!rc.querySelector("[data-hook='avp-badge']");

          if (rContent) {
            data.reviews.push({
              author: rc.querySelector(".a-profile-name")?.innerText.trim() || "Amazon Customer",
              rating: rRatingMatch ? parseFloat(rRatingMatch[1]) : 5.0,
              title: rTitle,
              content: rContent,
              verified_purchase: rVerified
            });
          }
        });
      }
    }

    // --- WALMART ---
    else if (hostname.includes("walmart.")) {
      const titleElem = document.querySelector("h1[itemprop='name']") || document.querySelector("h1");
      if (titleElem && !data.title) data.title = titleElem.innerText.trim();

      const priceElem = document.querySelector("[itemprop='price']") || document.querySelector("[data-testid='item-price']");
      if (priceElem && !data.price) {
        const parsed = parsePriceString(priceElem.innerText);
        if (parsed.val) data.price = parsed.val;
      }
    }

    // --- EBAY ---
    else if (hostname.includes("ebay.")) {
      const titleElem = document.querySelector(".x-item-title__mainTitle") || document.querySelector("h1.vi-title");
      if (titleElem && !data.title) data.title = titleElem.innerText.trim();

      const priceElem = document.querySelector(".x-price-primary") || document.querySelector(".notranslate");
      if (priceElem && !data.price) {
        const parsed = parsePriceString(priceElem.innerText);
        if (parsed.val) data.price = parsed.val;
      }
    }

    // 3. OpenGraph / Generic meta tags
    if (!data.title) {
      const ogTitle = document.querySelector('meta[property="og:title"]');
      if (ogTitle) data.title = ogTitle.content.trim();
      else if (document.title) data.title = document.title.trim();
    }

    if (!data.price) {
      const ogPrice = document.querySelector('meta[property="og:price:amount"]') || document.querySelector('meta[property="product:price:amount"]');
      if (ogPrice) data.price = parseFloat(ogPrice.content);
    }

    return data;
  }

  function findProductInJsonLd(obj) {
    if (!obj) return null;
    if (obj["@type"] === "Product" || obj["@type"] === "http://schema.org/Product") {
      return obj;
    }
    if (Array.isArray(obj["@graph"])) {
      for (const item of obj["@graph"]) {
        const res = findProductInJsonLd(item);
        if (res) return res;
      }
    }
    if (Array.isArray(obj)) {
      for (const item of obj) {
        const res = findProductInJsonLd(item);
        if (res) return res;
      }
    }
    return null;
  }

  function parsePriceString(str) {
    if (!str) return { val: null, currency: "USD" };
    let currency = "USD";
    if (str.includes("£")) currency = "GBP";
    else if (str.includes("€")) currency = "EUR";
    else if (str.includes("¥")) currency = "JPY";
    else if (str.includes("₹")) currency = "INR";

    const cleaned = str.replace(/[^0-9.]/g, "");
    const val = parseFloat(cleaned);
    return { val: isNaN(val) ? null : val, currency };
  }

  /* ------------------------------------------------------------------ UI
   * The tag and drawer live in a shadow root so the shop's CSS can't restyle
   * them and ours can't leak into the shop. All gateway text is inserted with
   * textContent: model output and review text are untrusted. */

  const DEAL_WORDS = {
    "Great Deal": "Real discount", "Fair Price": "Fair price", "Overpriced": "Above list price",
    "Suspiciously Cheap / Potential Counterfeit": "Too cheap to trust"
  };
  const REVIEW_WORDS = {
    "Low Risk": "Reviews look genuine", "Moderate Risk": "Some reviews look off",
    "High Risk - Suspicious Patterns": "Reviews likely manufactured"
  };
  const TONE = { "Strong Buy": "good", "Consider": "mid", "Caution": "mid", "Do Not Buy": "bad" };
  const ENGINE = { openai: "OpenAI", anthropic: "Anthropic", gemini: "Gemini", groq: "Groq", mock: "Offline rules" };

  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (k === "class") n.className = v; else if (k === "text") n.textContent = v; else n.setAttribute(k, v);
    });
    kids.flat().forEach((k) => k != null && n.append(k));
    return n;
  }

  function looksLikeProductPage(data) {
    const hasJsonLd = [...document.querySelectorAll('script[type="application/ld+json"]')]
      .some((s) => { try { return !!findProductInJsonLd(JSON.parse(s.textContent)); } catch (e) { return false; } });
    const ogProduct = /product/i.test(document.querySelector('meta[property="og:type"]')?.content || "");
    return Boolean(data.title) && (hasJsonLd || ogProduct || (data.price != null && data.title.length >= 5));
  }

  let shadow = null;
  function mount() {
    if (shadow) return shadow;
    const host = el("div", { id: "shopsplain-root" });
    host.style.cssText = "all: initial; position: fixed; z-index: 2147483646; right: 0; bottom: 0;";
    shadow = host.attachShadow({ mode: "open" });
    shadow.append(el("link", { rel: "stylesheet", href: chrome.runtime.getURL("drawer.css") }));
    document.documentElement.append(host);
    return shadow;
  }

  function injectShopSplainBadge() {
    const data = extractProductData();
    if (!looksLikeProductPage(data)) return;
    const root = mount();
    if (root.getElementById("tag")) return;

    chrome.runtime.sendMessage({ type: "SHOPSPLAIN_PRODUCT_EXTRACTED", payload: data });

    const tag = el("button", { id: "tag", type: "button", "aria-label": "ShopSplain: should you buy this?" },
      el("span", { class: "hole", "aria-hidden": "true" }), el("span", { text: "Should I buy it?" }));
    tag.addEventListener("click", () => toggleDrawer(extractProductData()));
    root.append(tag);
  }

  function gateway(path, body) {
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage({ type: "SHOPSPLAIN_API", path, method: "POST", body }, (res) => {
        if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
        if (!res || !res.ok) return reject(new Error((res && res.error) || "No response"));
        resolve(res.data);
      });
    });
  }

  async function toggleDrawer(productData) {
    const root = mount();
    const existing = root.getElementById("drawer");
    if (existing) { existing.remove(); return; }

    const body = el("div", { class: "body", "aria-live": "polite" }, el("p", { class: "wait", text: "Reading the page…" }));
    const close = el("button", { class: "close", type: "button", "aria-label": "Close", text: "×" });
    const drawer = el("section", { id: "drawer", role: "dialog", "aria-label": "ShopSplain verdict" },
      el("header", {}, el("span", { class: "brand", text: "ShopSplain" }), close), body);
    close.addEventListener("click", () => drawer.remove());
    root.append(drawer);
    close.focus();

    try {
      const r = await gateway("/api/analyze-product", productData);
      const route = (r.failover_history || []).length
        ? `${ENGINE[r.provider_used] || r.provider_used} answered after ${r.failover_history.length} engine(s) failed or rested.`
        : `Answered by ${ENGINE[r.provider_used] || r.provider_used}.`;
      body.replaceChildren(
        el("p", { class: "title", text: productData.title }),
        el("div", { class: "verdict", "data-tone": TONE[r.verdict] || "mid", text: r.verdict }),
        el("div", { class: "score" }, el("b", { text: String(r.score) }), "/100"),
        el("div", { class: "chips" },
          el("span", { text: DEAL_WORDS[r.deal_assessment] || r.deal_assessment }),
          el("span", { text: REVIEW_WORDS[r.fake_review_risk] || r.fake_review_risk })),
        el("p", { text: r.summary }),
        el("ul", {},
          (r.pros || []).slice(0, 3).map((t) => el("li", { class: "pro", text: t })),
          (r.cons || []).slice(0, 2).map((t) => el("li", { class: "con", text: t }))),
        el("p", { class: "route", text: route }),
        r.simulated ? el("p", { class: "route sim", text: "No API key for that engine, so the offline rules engine answered." }) : null
      );
    } catch (e) {
      body.replaceChildren(
        el("p", { class: "err", text: "Couldn't reach the ShopSplain gateway." }),
        el("p", { class: "route", text: "Start it with: docker compose up -d (or uvicorn gateway.main:app). You can change its address in the extension popup." })
      );
    }
  }

  // Popup asks the page for its product data
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message.action === "GET_PRODUCT_DATA") {
      sendResponse({ status: "success", data: extractProductData() });
    }
    return false;
  });

  if (document.readyState === "complete" || document.readyState === "interactive") {
    setTimeout(injectShopSplainBadge, 800);
  } else {
    window.addEventListener("DOMContentLoaded", () => setTimeout(injectShopSplainBadge, 800));
  }
})();
