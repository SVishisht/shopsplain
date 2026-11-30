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

          // Offers / Price (AggregateOffer carries lowPrice instead of price)
          const offers = Array.isArray(productObj.offers) ? productObj.offers[0] : productObj.offers;
          if (offers) {
            const offerPrice = offers.price != null ? offers.price : offers.lowPrice;
            if (offerPrice != null && !isNaN(parseFloat(offerPrice))) data.price = parseFloat(offerPrice);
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

    // Some shops (e.g. Shopify themes) publish the rating as its own AggregateRating block.
    if (data.rating == null) {
      for (const script of jsonLdScripts) {
        try {
          const rating = findTypeInJsonLd(JSON.parse(script.textContent.trim()), ["AggregateRating"]);
          if (rating && rating.ratingValue) {
            data.rating = parseFloat(rating.ratingValue);
            const count = rating.reviewCount || rating.ratingCount;
            if (count) data.review_count = parseInt(count, 10);
            break;
          }
        } catch (e) { /* ignore */ }
      }
    }

    // 2. Platform-Specific DOM Selectors Fallback / Augmentation
    const hostname = window.location.hostname;

    // --- AMAZON ---
    if (hostname.includes("amazon.")) {
      const titleElem = document.getElementById("productTitle");
      if (titleElem) data.title = titleElem.innerText.trim();

      // Only read prices from the buy box. The first .a-price on the page is often a
      // carousel of other products (and the only price at all when this item is out of stock).
      // Amazon renders several buy-box containers, some with an empty price, so try each in turn.
      const priceBoxes = [...document.querySelectorAll(
        "#corePriceDisplay_desktop_feature_div, #corePrice_desktop, #corePrice_feature_div, #apex_desktop, #apex_offerDisplay_desktop")];
      const readAmazonPrice = (box) => {
        const off = box.querySelector(".a-price:not(.a-text-price) .a-offscreen");
        if (off && off.textContent.trim()) return parsePriceString(off.textContent);
        const whole = box.querySelector(".a-price:not(.a-text-price) .a-price-whole");
        if (!whole) return { val: null };
        const frac = box.querySelector(".a-price:not(.a-text-price) .a-price-fraction");
        const w = whole.textContent.replace(/[^0-9]/g, "");
        const f = frac ? frac.textContent.replace(/[^0-9]/g, "") : "";
        const symbol = box.querySelector(".a-price-symbol")?.textContent || "";
        return w ? { val: parseFloat(`${w}.${f || "00"}`), currency: parsePriceString(symbol + "0").currency } : { val: null };
      };

      data.price = null;
      for (const box of priceBoxes) {
        const parsed = readAmazonPrice(box);
        if (parsed.val) { data.price = parsed.val; data.currency = parsed.currency; break; }
      }
      if (data.price == null) {
        const legacy = document.getElementById("priceblock_ourprice") || document.getElementById("priceblock_dealprice");
        const parsed = legacy ? parsePriceString(legacy.textContent) : { val: null };
        if (parsed.val) { data.price = parsed.val; data.currency = parsed.currency; }
      }

      // List / M.R.P. price shown struck through next to the deal price.
      if (data.price != null) {
        for (const box of priceBoxes) {
          const found = [...box.querySelectorAll(".basisPrice .a-offscreen, .a-text-price .a-offscreen")]
            .map((e) => parsePriceString(e.textContent).val).find((v) => v && v > data.price);
          if (found) { data.original_price = found; break; }
        }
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

      // Amazon marks review cards with data-hook="review"; the old ".review" class is gone.
      const reviewCards = document.querySelectorAll("[data-hook='review'], .review");
      if (reviewCards.length > 0) {
        data.reviews = [];
        reviewCards.forEach((rc, idx) => {
          if (idx >= 6) return;
          const rTitle = rc.querySelector("[data-hook='reviewTitle'], [data-hook='review-title'], .review-title span")?.innerText.trim() || "";
          const rContent = rc.querySelector("[data-hook='reviewText'], [data-hook='review-body'], .review-text span")?.innerText.trim() || "";
          const rRatingText = rc.querySelector(".review-rating span, [data-hook='review-star-rating']")?.innerText || "5.0";
          const rRatingMatch = rRatingText.match(/([0-9.]+)/);
          const rVerified = !!rc.querySelector("[data-hook='avp-badge'], [data-hook='avp-badge-linkless']") ||
            /verified purchase/i.test(rc.querySelector("[data-hook='review-badges'], [data-hook='format-strip-linkless']")?.textContent || "");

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

  // "@type" can be a string, a full schema.org URL, or an array of either.
  function hasType(obj, types) {
    return [].concat(obj["@type"] || []).some((t) => types.includes(String(t).replace(/^https?:\/\/schema\.org\//, "")));
  }

  function findTypeInJsonLd(obj, types) {
    if (!obj || typeof obj !== "object") return null;
    if (Array.isArray(obj)) {
      for (const item of obj) {
        const res = findTypeInJsonLd(item, types);
        if (res) return res;
      }
      return null;
    }
    if (hasType(obj, types)) return obj;
    if (Array.isArray(obj["@graph"])) return findTypeInJsonLd(obj["@graph"], types);
    return null;
  }

  // ProductGroup is what Shopify and other variant-heavy shops publish.
  function findProductInJsonLd(obj) {
    return findTypeInJsonLd(obj, ["Product", "ProductGroup"]);
  }

  function parsePriceString(str) {
    if (!str) return { val: null, currency: "USD" };
    let currency = "USD";
    if (str.includes("£")) currency = "GBP";
    else if (str.includes("€")) currency = "EUR";
    else if (str.includes("¥")) currency = "JPY";
    else if (str.includes("₹")) currency = "INR";

    // "1,299.00" (US/IN) vs "1.299,00" (EU): whichever separator comes last is the decimal one.
    let cleaned = str.replace(/[^0-9.,]/g, "");
    if (cleaned.lastIndexOf(",") > cleaned.lastIndexOf(".") && /,\d{1,2}$/.test(cleaned)) {
      cleaned = cleaned.replace(/\./g, "").replace(",", ".");
    } else {
      cleaned = cleaned.replace(/,/g, "");
    }
    const val = parseFloat(cleaned);
    return { val: isNaN(val) ? null : val, currency };
  }

  /* ------------------------------------------------------------------ assistant
   * The pixel assistant lives in buddy.js. This part decides whether to show it
   * and connects it to the gateway through the service worker. */

  function looksLikeProductPage(data) {
    const hasJsonLd = [...document.querySelectorAll('script[type="application/ld+json"]')]
      .some((s) => { try { return !!findProductInJsonLd(JSON.parse(s.textContent)); } catch (e) { return false; } });
    const ogProduct = /product/i.test(document.querySelector('meta[property="og:type"]')?.content || "");
    const amazonItem = !!document.getElementById("productTitle");
    return Boolean(data.title) && (hasJsonLd || ogProduct || amazonItem || (data.price != null && data.title.length >= 5));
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

  let buddy = null;
  async function startAssistant() {
    const data = extractProductData();
    if (!looksLikeProductPage(data) || buddy || !window.ShopSplainBuddy) return;
    chrome.runtime.sendMessage({ type: "SHOPSPLAIN_PRODUCT_EXTRACTED", payload: data });

    const { buddyEnabled = true, buddySound = false, buddyPos = null, hiddenSites = [] } =
      await chrome.storage.sync.get(["buddyEnabled", "buddySound", "buddyPos", "hiddenSites"]);
    if (!buddyEnabled || hiddenSites.includes(location.hostname)) return;

    // Greet once per page per tab session; after that he waits quietly to be clicked.
    const seenKey = `shopsplain:greeted:${location.pathname}`;
    let quiet = false;
    try { quiet = sessionStorage.getItem(seenKey) === "1"; sessionStorage.setItem(seenKey, "1"); } catch (e) { /* storage blocked */ }

    buddy = window.ShopSplainBuddy.mount({
      getProduct: extractProductData,
      ask: gateway,
      settings: { sound: buddySound, pos: buddyPos, quiet },
      saveSettings: (patch) => {
        const map = { sound: "buddySound", pos: "buddyPos" };
        const out = {};
        Object.entries(patch).forEach(([k, v]) => { out[map[k] || k] = v; });
        chrome.storage.sync.set(out);
      },
      hideOnSite: async (host) => {
        const { hiddenSites: list = [] } = await chrome.storage.sync.get("hiddenSites");
        if (!list.includes(host)) chrome.storage.sync.set({ hiddenSites: list.concat(host) });
      },
    });
  }

  // Turning the assistant off in the popup removes it from open tabs straight away.
  chrome.storage.onChanged.addListener((changes) => {
    if (changes.buddyEnabled && changes.buddyEnabled.newValue === false && buddy) { buddy.remove(); buddy = null; }
    if (changes.buddyEnabled && changes.buddyEnabled.newValue === true && !buddy) startAssistant();
  });

  // Popup asks the page for its product data
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message.action === "GET_PRODUCT_DATA") {
      sendResponse({ status: "success", data: extractProductData() });
    }
    return false;
  });

  if (document.readyState === "complete" || document.readyState === "interactive") {
    setTimeout(startAssistant, 800);
  } else {
    window.addEventListener("DOMContentLoaded", () => setTimeout(startAssistant, 800));
  }
})();
