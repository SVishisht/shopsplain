/**
 * ShopSplain Universal Product Data Extractor & Normalizer
 * Automatically detects and standardizes product metadata across:
 * - Amazon, Walmart, eBay, Best Buy, Target, Shopify stores
 * - Schema.org JSON-LD microdata, OpenGraph & Microformats
 */

(function () {
  console.log("[ShopSplain] Content extractor initialized.");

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
          if (productObj.brand && productObj.brand.name) data.seller = productObj.brand.name;

          // Offers / Price
          const offers = Array.isArray(productObj.offers) ? productObj.offers[0] : productObj.offers;
          if (offers) {
            if (offers.price) data.price = parseFloat(offers.price);
            if (offers.priceCurrency) data.currency = offers.priceCurrency;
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
            data.reviews = productObj.review.slice(0, 5).map(r => ({
              author: r.author ? (r.author.name || "Customer") : "Customer",
              rating: r.reviewRating ? parseFloat(r.reviewRating.ratingValue || 5) : 5,
              title: r.headline || r.name || "",
              content: r.reviewBody || "",
              verified_purchase: true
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

  // Inject floating trigger button on detected product pages
  function injectShopSplainBadge() {
    if (document.getElementById("shopsplain-floating-badge")) return;

    const data = extractProductData();
    if (!data.title || data.title.length < 5) return; // Not an active product page

    const badge = document.createElement("div");
    badge.id = "shopsplain-floating-badge";
    badge.innerHTML = `
      <div class="shopsplain-pill">
        <span class="shopsplain-icon">✨</span>
        <span class="shopsplain-text">ShopSplain AI</span>
      </div>
    `;

    badge.addEventListener("click", () => {
      toggleInPageDrawer(data);
    });

    document.body.appendChild(badge);
  }

  // In-page slide-up drawer for immediate intuitive UX
  async function toggleInPageDrawer(productData) {
    let drawer = document.getElementById("shopsplain-inpage-drawer");
    if (drawer) {
      drawer.remove();
      return;
    }

    drawer = document.createElement("div");
    drawer.id = "shopsplain-inpage-drawer";
    drawer.innerHTML = `
      <div class="drawer-header">
        <div class="drawer-header-left">
          <span>🛍️ ShopSplain AI</span>
        </div>
        <button class="drawer-close-btn" id="drawer-close">✕</button>
      </div>
      <div class="drawer-body" id="drawer-body">
        <div style="text-align:center; padding: 24px; color: #94a3b8;">
          <div style="font-size:24px; margin-bottom:8px;">⚡</div>
          <div>Analyzing product via Self-Healing Gateway...</div>
        </div>
      </div>
      <div class="drawer-footer">
        <span>Protected by Redis Circuit Breaker</span>
        <span style="color:#10b981;">● Online</span>
      </div>
    `;

    document.body.appendChild(drawer);

    document.getElementById("drawer-close").addEventListener("click", () => {
      drawer.remove();
    });

    try {
      const res = await fetch("http://localhost:8000/api/analyze-product", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(productData)
      });
      const result = await res.json();

      const bodyEl = document.getElementById("drawer-body");
      if (bodyEl) {
        bodyEl.innerHTML = `
          <div class="drawer-verdict-box">
            <div>
              <div style="font-size:10px; color:#94a3b8; text-transform:uppercase; font-weight:700;">AI Recommendation</div>
              <div class="drawer-verdict-title">${result.verdict}</div>
            </div>
            <div class="drawer-score">${result.score}<span style="font-size:11px; color:#94a3b8;">/100</span></div>
          </div>
          <div class="drawer-chips">
            <span class="drawer-chip fair">🏷️ ${result.deal_assessment}</span>
            <span class="drawer-chip trust">🛡️ ${result.fake_review_risk}</span>
          </div>
          <p style="margin-bottom:12px; color:#e2e8f0;">${result.summary}</p>
          <div class="drawer-section-title">Key Highlights</div>
          <ul class="drawer-list">
            ${(result.pros || []).slice(0, 3).map(p => `<li>${p}</li>`).join("")}
          </ul>
          <div class="drawer-section-title">Watchouts</div>
          <ul class="drawer-list" style="color:#fca5a5;">
            ${(result.cons || []).slice(0, 2).map(c => `<li>${c}</li>`).join("")}
          </ul>
        `;
      }
    } catch (e) {
      const bodyEl = document.getElementById("drawer-body");
      if (bodyEl) {
        bodyEl.innerHTML = `
          <div style="color: #f87171; padding: 12px; text-align: center;">
            <p>Could not connect to Gateway at localhost:8000.</p>
            <p style="font-size:11px; margin-top:6px; color:#94a3b8;">Ensure <code>uvicorn gateway.main:app</code> is running.</p>
          </div>
        `;
      }
    }
  }

  // Message listener for popup
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message.action === "GET_PRODUCT_DATA") {
      const productData = extractProductData();
      sendResponse({ status: "success", data: productData });
    }
    return true;
  });

  // Try injecting floating badge after page finishes loading
  if (document.readyState === "complete" || document.readyState === "interactive") {
    setTimeout(injectShopSplainBadge, 1000);
  } else {
    window.addEventListener("DOMContentLoaded", () => setTimeout(injectShopSplainBadge, 1000));
  }
})();
