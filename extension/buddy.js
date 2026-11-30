/**
 * Splain, ShopSplain's in-page assistant: a pixel-art nerd who pops up on product pages,
 * offers to check the listing, wags his finger while thinking, and answers in a
 * plain, serious speech bubble.
 *
 * Exposes window.ShopSplainBuddy.mount(options). Everything lives in a shadow root,
 * and every piece of gateway/model text is inserted with textContent.
 */
(function () {
  "use strict";

  const SPRITE = window.SHOPSPLAIN_SPRITE;
  const ENGINE = { openai: "OpenAI", anthropic: "Anthropic", gemini: "Gemini", groq: "Groq", mock: "the offline rules engine" };
  const DEAL_WORDS = {
    "Great Deal": "Real discount", "Fair Price": "Fair price", "Overpriced": "Above list price",
    "Suspiciously Cheap / Potential Counterfeit": "Too cheap to trust",
  };
  const REVIEW_WORDS = {
    "Low Risk": "Reviews look genuine", "Moderate Risk": "Some reviews look off",
    "High Risk - Suspicious Patterns": "Reviews look manufactured",
  };
  const TONE = { "Strong Buy": "good", "Consider": "mid", "Caution": "mid", "Do Not Buy": "bad" };
  const QUICK = [
    ["Is the price fair?", "Is this price fair, or should I wait for a sale?"],
    ["Are the reviews real?", "Are any of these reviews fake or paid for?"],
    ["What goes wrong?", "What problems do buyers complain about?"],
  ];
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* Splain's voice: a friendly pedant who corrects the listing, never the shopper.
     These are his own lines; answers from the gateway already arrive in his voice. */
  const LINES = {
    greet: "Before you buy this, may I check the price and the reviews? I have a system.",
    greetDiscount: (off) => `${off}% off? I have questions. Want me to check it before you buy?`,
    greetFewReviews: (r, n) => `A ${r}★ rating from only ${n} reviews? Statistically suspicious. Want me to check?`,
    thinkingSay: "Hmm. One moment…",
    pending: "Consulting my notes…",
    verdictSay: { good: "Um, actually… this one's good.", bad: "Um, actually… I'd skip it.", mid: "Um, actually… it depends." },
    errorSay: "Um, actually… I'm stuck.",
    errorLead: "I can't reach the ShopSplain gateway, which is technically my brain.",
    askError: "Um, actually, I couldn't get an answer just now. Try again in a moment.",
    pokes: [
      ["Please stop poking me.", "I'm trying to look smart."],
      ["Um, actually, that's my face."],
      ["Poking is not a supported input method.", "Try the buttons."],
    ],
    // Fun facts for when you hover over him. Each is well documented.
    facts: [
      "Fun fact: the shopping trolley was invented in 1937 by Sylvan Goldman, an Oklahoma grocer.",
      "Fun fact: the first barcode scanned at a checkout was on a pack of Wrigley's gum, in 1974.",
      "Fun fact: prices ending in .99 are called charm pricing. It works on everyone. Even me.",
      "Fun fact: one of the first secure online purchases was a Sting CD, in 1994.",
    ],
  };

  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (v == null) return;
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else n.setAttribute(k, v);
    });
    kids.flat().forEach((k) => k != null && n.append(k));
    return n;
  }

  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  function money(v, cur) {
    if (v == null) return "";
    try { return new Intl.NumberFormat(undefined, { style: "currency", currency: cur || "USD" }).format(v); }
    catch (_) { return String(v); }
  }

  /* ---------------------------------------------------------------- sprite
   * One <svg> holds every frame as a <g>; switching frames toggles a data
   * attribute. Horizontal runs of one colour become one <rect>. */
  function buildSprite() {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${SPRITE.w} ${SPRITE.h}`);
    svg.setAttribute("shape-rendering", "crispEdges");
    svg.setAttribute("aria-hidden", "true");
    Object.entries(SPRITE.frames).forEach(([name, rows]) => {
      const g = document.createElementNS(NS, "g");
      g.setAttribute("data-f", name);
      rows.forEach((row, y) => {
        let x = 0;
        while (x < row.length) {
          const c = row[x];
          let end = x + 1;
          while (end < row.length && row[end] === c) end++;
          if (c !== ".") {
            const r = document.createElementNS(NS, "rect");
            r.setAttribute("x", x); r.setAttribute("y", y);
            r.setAttribute("width", end - x); r.setAttribute("height", 1);
            r.setAttribute("fill", SPRITE.palette[c]);
            g.append(r);
          }
          x = end;
        }
      });
      svg.append(g);
    });
    return svg;
  }

  /* ---------------------------------------------------------------- sound
   * Tiny 8-bit blips made with Web Audio: no audio files, off by default. */
  const Sound = {
    on: false,
    ctx: null,
    play(notes, step = 0.07) {
      if (!this.on) return;
      try {
        this.ctx = this.ctx || new AudioContext();
        const t0 = this.ctx.currentTime;
        notes.forEach((f, i) => {
          const o = this.ctx.createOscillator();
          const g = this.ctx.createGain();
          o.type = "square";
          o.frequency.value = f;
          g.gain.setValueAtTime(0.035, t0 + i * step);
          g.gain.exponentialRampToValueAtTime(0.0001, t0 + i * step + step * 0.95);
          o.connect(g).connect(this.ctx.destination);
          o.start(t0 + i * step);
          o.stop(t0 + i * step + step);
        });
      } catch (_) { /* audio unavailable: stay silent */ }
    },
    pop() { this.play([660, 990]); },
    click() { this.play([520], 0.04); },
    verdict(tone) {
      this.play(tone === "good" ? [523, 659, 784, 1047] : tone === "bad" ? [392, 330, 262] : [523, 587, 523]);
    },
  };

  /* ---------------------------------------------------------------- mount */
  function mount(options) {
    const { getProduct, ask, settings, saveSettings, hideOnSite } = options;
    Sound.on = Boolean(settings.sound);

    const host = el("div", { id: "shopsplain-buddy-root" });
    host.style.cssText = "all: initial; position: fixed; z-index: 2147483646; inset: auto 0 0 auto;";
    const root = host.attachShadow({ mode: "open" });
    root.append(el("link", { rel: "stylesheet", href: chrome.runtime.getURL("buddy.css") }));

    const svg = buildSprite();
    const spriteBtn = el("button", { class: "sprite", type: "button", "aria-label": "Splain, your shopping assistant", "aria-expanded": "false" }, svg);
    const tip = el("div", { class: "tip", role: "tooltip", hidden: "" });
    const shadow = el("span", { class: "floor", "aria-hidden": "true" });
    const body = el("div", { class: "body", "aria-live": "polite" });
    const say = el("span", { class: "say", text: "Um, actually…" });
    const menuBtn = el("button", { class: "icon", type: "button", "aria-label": "Assistant options", "aria-haspopup": "true", text: "⋯" });
    const closeBtn = el("button", { class: "icon", type: "button", "aria-label": "Close", text: "×" });
    const menu = el("div", { class: "menu", role: "menu", hidden: "" });
    const bubble = el("section", { class: "bubble", role: "dialog", "aria-label": "Splain", hidden: "" },
      el("header", {}, say, el("span", { class: "tools" }, menuBtn, closeBtn)), menu, body);
    const stage = el("div", { class: "stage" }, shadow, spriteBtn);
    const wrap = el("div", { class: "buddy is-entering" }, stage);
    root.append(wrap, bubble, tip);
    document.documentElement.append(host);

    /* ---- position (draggable, remembered) ---- */
    let pos = settings.pos || { right: 20, bottom: 16 };
    function place() {
      const maxR = Math.max(0, innerWidth - 140), maxB = Math.max(0, innerHeight - 110);
      pos = { right: Math.min(Math.max(0, pos.right), maxR), bottom: Math.min(Math.max(0, pos.bottom), maxB) };
      wrap.style.right = `${pos.right}px`;
      wrap.style.bottom = `${pos.bottom}px`;
      if (bubble.hidden) return;
      // Fit the bubble to whichever side of the mascot has more room, and keep it on screen.
      const sr = { left: innerWidth - pos.right - 132, right: innerWidth - pos.right,
                   top: innerHeight - pos.bottom - 102, bottom: innerHeight - pos.bottom };
      const bw = Math.min(340, innerWidth - 16);
      bubble.style.width = `${bw}px`;
      bubble.style.left = `${Math.min(Math.max(8, sr.right - bw), innerWidth - bw - 8)}px`;
      const above = sr.top - 18, below = innerHeight - sr.bottom - 18;
      if (above >= 260 || above >= below) {
        bubble.style.top = "auto";
        bubble.style.bottom = `${innerHeight - sr.top + 10}px`;
        bubble.style.maxHeight = `${Math.max(160, above)}px`;
      } else {
        bubble.style.bottom = "auto";
        bubble.style.top = `${sr.bottom + 10}px`;
        bubble.style.maxHeight = `${Math.max(160, below)}px`;
      }
    }
    place();
    addEventListener("resize", place);

    /* ---- moods and frames ---- */
    let mood = "rest";
    let look = "idle";
    let timer = null;
    let talkLeft = 0;
    function show(frame) { svg.setAttribute("data-frame", frame); }
    function setMood(next) {
      mood = next;
      wrap.dataset.mood = next;
      clearTimeout(timer);
      tick();
    }
    function tick() {
      if (mood === "think") {
        show(reduceMotion ? "think_a" : svg.getAttribute("data-frame") === "think_a" ? "think_b" : "think_a");
        timer = setTimeout(tick, 230);
      } else if (mood === "talk") {
        show(svg.getAttribute("data-frame") === "talk" ? look : "talk");
        talkLeft -= 1;
        timer = talkLeft > 0 && !reduceMotion ? setTimeout(tick, 150) : setTimeout(() => setMood("idle"), 150);
      } else {
        const base = mood === "rest" ? "rest" : look;
        show(base);
        // Blink every few seconds
        timer = setTimeout(() => {
          if (mood === "idle" || mood === "rest") {
            show(mood === "rest" ? "rest_blink" : "blink");
            timer = setTimeout(tick, 130);
          }
        }, 2200 + Math.random() * 3800);
      }
    }
    function speak(cycles = 6) { talkLeft = cycles; setMood("talk"); }

    // Eyes follow the pointer (left / centre / right)
    let raf = 0;
    addEventListener("pointermove", (e) => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        const r = spriteBtn.getBoundingClientRect();
        const dx = e.clientX - (r.left + r.width * 0.62);
        const next = dx < -60 ? "look_left" : dx > 60 ? "look_right" : "idle";
        if (next !== look) {
          look = next;
          if (mood === "idle") show(look);
        }
      });
    }, { passive: true });
    let tipTimer = null;
    let factIndex = Math.floor(Math.random() * LINES.facts.length);
    spriteBtn.addEventListener("pointerenter", () => {
      if (mood === "rest") setMood("idle");
      clearTimeout(tipTimer);
      tipTimer = setTimeout(() => {
        if (!bubble.hidden || drag) return;
        tip.textContent = LINES.facts[factIndex++ % LINES.facts.length];
        tip.hidden = false;
        const sr = spriteBtn.getBoundingClientRect();
        tip.style.left = `${Math.min(Math.max(8, sr.right - 260), innerWidth - 268)}px`;
        tip.style.bottom = `${innerHeight - sr.top + 6}px`;
      }, 900);
    });
    spriteBtn.addEventListener("pointerleave", () => { clearTimeout(tipTimer); tip.hidden = true; });

    /* ---- bubble open/close ---- */
    function openBubble() {
      tip.hidden = true;
      bubble.hidden = false;
      spriteBtn.setAttribute("aria-expanded", "true");
      place();
    }
    function closeBubble() {
      bubble.hidden = true;
      menu.hidden = true;
      spriteBtn.setAttribute("aria-expanded", "false");
      if (mood !== "think") setMood("rest");
    }
    closeBtn.addEventListener("click", () => { Sound.click(); closeBubble(); spriteBtn.focus(); });
    root.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeBubble(); spriteBtn.focus(); } });

    /* ---- menu ---- */
    function renderMenu() {
      const item = (label, fn) => {
        const b = el("button", { type: "button", role: "menuitem", text: label });
        b.addEventListener("click", () => { fn(); renderMenu(); });
        return b;
      };
      menu.replaceChildren(
        item(Sound.on ? "Turn sounds off" : "Turn sounds on", () => {
          Sound.on = !Sound.on; saveSettings({ sound: Sound.on }); Sound.click();
        }),
        item("Move back to the corner", () => { pos = { right: 20, bottom: 16 }; place(); saveSettings({ pos }); menu.hidden = true; }),
        item(`Hide on ${location.hostname}`, () => { hideOnSite(location.hostname); host.remove(); }),
      );
    }
    menuBtn.addEventListener("click", () => { renderMenu(); menu.hidden = !menu.hidden; });

    /* ---- drag vs click on the sprite ---- */
    let drag = null;
    spriteBtn.addEventListener("pointerdown", (e) => {
      drag = { x: e.clientX, y: e.clientY, right: pos.right, bottom: pos.bottom, moved: false };
      spriteBtn.setPointerCapture(e.pointerId);
    });
    spriteBtn.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 5) return;
      drag.moved = true;
      wrap.classList.add("is-dragging");
      pos = { right: drag.right - dx, bottom: drag.bottom - dy };
      place();
    });
    spriteBtn.addEventListener("pointerup", () => {
      if (drag && drag.moved) { saveSettings({ pos }); wrap.classList.remove("is-dragging"); }
      else if (drag) onSpriteClick();
      drag = null;
    });
    spriteBtn.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSpriteClick(); }
    });

    let pokes = [];
    function onSpriteClick() {
      Sound.click();
      const now = Date.now();
      pokes = pokes.filter((t) => now - t < 1500).concat(now);
      if (pokes.length >= 4 && mood !== "think") {
        pokes = [];
        renderLines(...LINES.pokes[Math.floor(Math.random() * LINES.pokes.length)]);
        openBubble(); speak(4);
        return;
      }
      if (bubble.hidden) { openBubble(); if (!lastView) greet(); else lastView(); speak(3); }
      else closeBubble();
    }

    /* ---------------------------------------------------------- views */
    let lastView = null;
    let result = null;
    const thread = [];

    function renderLines(...lines) {
      lastView = null;
      say.textContent = "Hey.";
      body.replaceChildren(...lines.map((t) => el("p", { text: t })));
      place();
    }

    function greet() {
      const p = getProduct();
      let line = LINES.greet;
      if (p.price != null && p.original_price && p.original_price > p.price) {
        const off = Math.round((1 - p.price / p.original_price) * 100);
        if (off >= 40) line = LINES.greetDiscount(off);
      } else if (p.rating >= 4.8 && p.review_count && p.review_count < 50) {
        line = LINES.greetFewReviews(p.rating, p.review_count);
      }
      const go = el("button", { class: "btn primary", type: "button", text: "Check it" });
      const later = el("button", { class: "btn", type: "button", text: "Not now" });
      go.addEventListener("click", () => analyse());
      later.addEventListener("click", () => { Sound.click(); closeBubble(); });
      say.textContent = "Um, actually…";
      body.replaceChildren(el("p", { class: "lead", text: line }), el("div", { class: "row" }, go, later));
      lastView = greet;
      place();
      setTimeout(() => go.focus({ preventScroll: true }), 30);
    }

    function thinkingLines(p) {
      const lines = [];
      lines.push(p.reviews && p.reviews.length ? `Cross-referencing ${p.reviews.length} review${p.reviews.length > 1 ? "s" : ""}…` : "Reading the small print…");
      if (p.price != null && p.original_price) lines.push(`Calculating the real discount on ${money(p.price, p.currency)}, to the cent…`);
      else if (p.price != null) lines.push(`Checking whether ${money(p.price, p.currency)} is actually fair…`);
      lines.push("Checking for copy-pasted praise…");
      if (p.review_count) lines.push(`Running the numbers on ${Number(p.review_count).toLocaleString()} ratings…`);
      return lines;
    }

    function thinking(lines) {
      say.textContent = LINES.thinkingSay;
      const line = el("p", { class: "lead", text: lines[0] });
      const bar = el("div", { class: "bar", "aria-hidden": "true" },
        Array.from({ length: 12 }, (_, i) => { const b = el("i"); b.style.animationDelay = `${i * 110}ms`; return b; }));
      body.replaceChildren(line, bar);
      place();
      let i = 0;
      const cycle = setInterval(() => { i = (i + 1) % lines.length; line.textContent = lines[i]; }, 1100);
      setMood("think");
      return () => clearInterval(cycle);
    }

    async function analyse() {
      Sound.click();
      const p = getProduct();
      const stop = thinking(thinkingLines(p));
      try {
        const [res] = await Promise.all([ask("/api/analyze-product", p), wait(reduceMotion ? 0 : 1600)]);
        result = res;
        stop();
        renderVerdict();
        Sound.verdict(TONE[result.verdict]);
        speak(6);
      } catch (e) {
        stop();
        renderError(e);
      }
    }

    function source(res) {
      if (res.cached) return "From my notes (saved answer, no new AI call)";
      const name = ENGINE[res.provider_used] || res.provider_used;
      // Simulated answers come from the offline rules engine whichever engine slot they filled,
      // so never name an AI provider that wasn't actually used.
      if (res.simulated) return "Answered by the offline rules engine";
      return `Answered by ${name}`;
    }

    function renderVerdict() {
      const r = result;
      const p = getProduct();
      const tone = TONE[r.verdict] || "mid";
      say.textContent = LINES.verdictSay[tone];
      const meter = el("div", { class: "meter", role: "img", "aria-label": `Score ${r.score} out of 100` },
        Array.from({ length: 10 }, (_, i) => el("i", { class: i < Math.round(r.score / 10) ? "on" : null })));
      const quick = el("div", { class: "chips ask" }, QUICK.map(([label, q]) => {
        const b = el("button", { type: "button", class: "chip", text: label });
        b.addEventListener("click", () => askQuestion(q, label));
        return b;
      }));
      const input = el("input", { type: "text", placeholder: "Ask about this product", "aria-label": "Ask about this product", maxlength: "300" });
      const form = el("form", { class: "askform" }, input, el("button", { class: "btn primary", type: "submit", text: "Ask" }));
      form.addEventListener("submit", (e) => { e.preventDefault(); const q = input.value.trim(); if (q) { input.value = ""; askQuestion(q, q); } });
      const answers = el("div", { class: "answers" }, thread.map(renderQA));
      body.replaceChildren(
        el("p", { class: "product", text: p.title }),
        el("div", { class: "verdict", "data-tone": tone, text: r.verdict }),
        el("div", { class: "score" }, meter, el("b", { text: `${r.score}` }), "/100"),
        el("div", { class: "chips" },
          el("span", { class: "tag", text: DEAL_WORDS[r.deal_assessment] || r.deal_assessment }),
          el("span", { class: "tag", text: REVIEW_WORDS[r.fake_review_risk] || r.fake_review_risk })),
        el("p", { text: r.summary }),
        r.nerd_note ? el("p", { class: "note", text: r.nerd_note }) : null,
        el("ul", {},
          (r.pros || []).slice(0, 2).map((t) => el("li", { class: "pro", text: t })),
          (r.cons || []).slice(0, 2).map((t) => el("li", { class: "con", text: t }))),
        answers, quick, form,
        el("p", { class: "foot", text: source(r) }),
      );
      lastView = renderVerdict;
      place();
    }

    function renderQA(item) {
      return el("div", { class: "qa" },
        el("p", { class: "q", text: item.label }),
        item.reply == null
          ? el("p", { class: "a pending", text: LINES.pending })
          : el("p", { class: `a${item.error ? " err" : ""}`, text: item.reply }),
        item.meta ? el("p", { class: "foot", text: item.meta }) : null);
    }

    async function askQuestion(q, label) {
      Sound.click();
      const item = { label, reply: null };
      thread.push(item);
      renderVerdict();
      body.querySelector(".answers").lastElementChild?.scrollIntoView({ block: "nearest" });
      setMood("think");
      try {
        // Each quick question is asked on its own, which lets the gateway answer
        // repeat questions from its cache instead of calling an AI again.
        const [res] = await Promise.all([
          ask("/api/chat", { messages: [{ role: "user", content: q }], product_context: getProduct() }),
          wait(reduceMotion ? 0 : 700)]);
        item.reply = res.reply;
        item.meta = source(res);
        speak(5);
      } catch (e) {
        item.reply = LINES.askError;
        item.error = true;
        setMood("idle");
      }
      renderVerdict();
      body.querySelector(".answers").lastElementChild?.scrollIntoView({ block: "nearest" });
    }

    function renderError() {
      say.textContent = LINES.errorSay;
      const retry = el("button", { class: "btn primary", type: "button", text: "Try again" });
      retry.addEventListener("click", () => analyse());
      body.replaceChildren(
        el("p", { class: "lead", text: LINES.errorLead }),
        el("p", { text: "Start it with docker compose up -d (or uvicorn), or check its address in the extension's popup." }),
        el("div", { class: "row" }, retry));
      lastView = renderError;
      place();
      setMood("rest");
    }

    /* ---- entrance ---- */
    setMood("rest");
    setTimeout(() => {
      wrap.classList.remove("is-entering");
      if (!settings.quiet) { openBubble(); greet(); speak(4); Sound.pop(); }
    }, reduceMotion ? 0 : 400);

    // Collapse the greeting if it's ignored
    setTimeout(() => { if (lastView === greet && !bubble.hidden && !bubble.matches(":focus-within")) closeBubble(); }, 16000);

    return { remove: () => host.remove(), analyse };
  }

  window.ShopSplainBuddy = { mount };
})();
