/* Builds the verdict receipt used by the landing page and the dashboard.
 * All text from the API goes in through textContent, never innerHTML: model output
 * and review text are untrusted. */
(function () {
  "use strict";

  const ENGINE = () => (window.ShopSplain && window.ShopSplain.ENGINE_NAMES) || {};
  const DEAL_WORDS = {
    "Great Deal": "Real discount", "Fair Price": "Fair", "Overpriced": "Above list price",
    "Suspiciously Cheap / Potential Counterfeit": "Too cheap to trust",
  };
  const REVIEW_WORDS = {
    "Low Risk": "Look genuine", "Moderate Risk": "Some look off", "High Risk - Suspicious Patterns": "Likely manufactured",
  };
  const TONE = { "Strong Buy": "good", "Consider": "mid", "Caution": "mid", "Do Not Buy": "bad" };

  function el(tag, attrs = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") n.className = v; else if (k === "text") n.textContent = v; else n.setAttribute(k, v);
    }
    kids.flat().forEach((k) => k != null && n.append(k));
    return n;
  }

  function money(v, cur) {
    if (v == null) return "";
    try { return new Intl.NumberFormat(undefined, { style: "currency", currency: cur || "USD" }).format(v); }
    catch (_) { return `${v} ${cur || ""}`.trim(); }
  }

  const line = (label, value) =>
    el("div", { class: "r-line" }, el("span", { text: label }), el("span", { class: "lead", "aria-hidden": "true" }), value);

  /* Rolling-digit counter: each digit is a column of 0-9 that scrolls into place. */
  function roller(n) {
    const wrap = el("span", { class: "r-score", "aria-label": `${n} out of 100` });
    String(n).split("").forEach((ch) => {
      const col = el("span");
      for (let d = 0; d <= 9; d++) col.append(el("span", { text: String(d) }));
      wrap.append(el("span", { class: "roller", "aria-hidden": "true" }, col));
      requestAnimationFrame(() => requestAnimationFrame(() => {
        col.style.transform = `translateY(-${Number(ch) * 1.45}em)`;
      }));
    });
    wrap.append(el("span", { text: "/100", "aria-hidden": "true" }));
    return wrap;
  }

  function routeNotes(res) {
    const names = ENGINE();
    const notes = (res.failover_history || []).map((h) => {
      const m = h.match(/'(\w+)'/);
      const who = m ? names[m[1]] || m[1] : "An engine";
      if (/circuit is OPEN/.test(h)) return el("p", { class: "skip", text: `${who} skipped (resting)` });
      if (/canary slot/.test(h)) return el("p", { class: "skip", text: `${who} skipped (busy with a test question)` });
      if (/no API key/.test(h)) return el("p", { class: "skip", text: `${who} skipped (not set up)` });
      const code = (h.match(/HTTP (\d{3})/) || [])[1];
      return el("p", { class: "skip", text: `${who} failed${code ? ` with error ${code}` : ""}` });
    });
    // Simulated answers come from the offline rules engine whichever engine slot they
    // filled, so never credit an AI provider that wasn't actually called.
    const name = res.simulated ? "the offline rules engine" : (names[res.provider_used] || res.provider_used);
    notes.push(el("p", { text: `Answered by ${name} in ${Math.round(res.latency_ms)} ms` }));
    if (res.simulated) {
      notes.push(el("p", { class: "sim", text: "No AI engine has a key here, so this is a rules-based answer." }));
    }
    return notes;
  }

  function header(slipNo) {
    const now = new Date();
    return el("div", { class: "r-head" },
      el("span", { class: "r-brand", text: "ShopSplain" }),
      el("span", { class: "r-meta" }, `Verdict slip ${String(slipNo).padStart(4, "0")}`, el("br"),
        now.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })));
  }

  function verdict(res, product, slipNo) {
    const r = el("article", { class: "receipt", "aria-live": "polite" });
    r.append(
      header(slipNo),
      el("hr", { class: "r-rule" }),
      el("p", { class: "r-title", text: product.title }),
      el("div", { class: "r-price" }, money(product.price, product.currency),
        product.original_price ? el("s", { text: money(product.original_price, product.currency) }) : null),
      el("hr", { class: "r-rule" }),
      el("div", { class: "r-verdict", "data-tone": TONE[res.verdict] || "mid", text: res.verdict }),
      line("Score", roller(res.score)),
      line("Price", el("strong", { text: DEAL_WORDS[res.deal_assessment] || res.deal_assessment })),
      line("Reviews", el("strong", { text: REVIEW_WORDS[res.fake_review_risk] || res.fake_review_risk })),
      el("p", { class: "r-summary", text: res.summary }),
      el("ul", { class: "r-list" },
        (res.pros || []).slice(0, 2).map((t) => el("li", { class: "pro", text: t })),
        (res.cons || []).slice(0, 2).map((t) => el("li", { class: "con", text: t }))),
      el("hr", { class: "r-rule" }),
      el("div", { class: "r-route" }, routeNotes(res)),
      el("div", { class: "barcode", "aria-hidden": "true" }),
    );
    return r;
  }

  function noSale(err, slipNo) {
    const r = el("article", { class: "receipt r-nosale", "aria-live": "polite" });
    r.append(
      header(slipNo), el("hr", { class: "r-rule" }),
      el("div", { class: "r-verdict", text: "No sale" }),
      el("p", { text: err.status === 503
        ? "Every engine is unplugged or resting, so there's nobody left to ask. Plug one back in and print again."
        : `The gateway returned an error: ${err.message}` }),
      el("div", { class: "barcode", "aria-hidden": "true" }),
    );
    return r;
  }

  /* Replace `target` with a freshly printed receipt; returns the new element. */
  function print(target, receipt) {
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) receipt.classList.add("is-printing");
    receipt.id = target.id;
    target.replaceWith(receipt);
    return receipt;
  }

  window.ShopSplainReceipt = { verdict, noSale, print, el, DEAL_WORDS, REVIEW_WORDS };
})();
