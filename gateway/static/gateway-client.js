/* ShopSplain gateway client.
 *
 * Talks to the FastAPI gateway when one is reachable. When the page is opened
 * without a gateway (as a file, or a static preview) it switches to a small
 * in-browser simulation that follows the same breaker rules, so the demo still
 * works and is clearly labelled as a simulation.
 */
(function () {
  "use strict";

  const PROVIDERS = ["openai", "anthropic", "gemini", "groq", "mock"];
  const CHAINS = {
    product_analysis: ["openai", "anthropic", "gemini", "groq", "mock"],
    sentiment_audit: ["anthropic", "openai", "gemini", "groq", "mock"],
    price_check: ["gemini", "groq", "openai", "mock"],
    chat: ["openai", "gemini", "groq", "anthropic", "mock"],
  };
  const RULES = { failures: 3, cooldown: 5, successes: 2, canaries: 1 };

  async function fetchJSON(url, options = {}, timeoutMs = 8000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(url, { ...options, signal: ctrl.signal });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const err = new Error(body.detail || `Request failed with ${res.status}`);
        err.status = res.status;
        throw err;
      }
      return body;
    } finally {
      clearTimeout(timer);
    }
  }

  // Operator token for public deployments (ADMIN_TOKEN). Kept for this tab only.
  const TOKEN_KEY = "shopsplain:adminToken";
  const getToken = () => { try { return sessionStorage.getItem(TOKEN_KEY) || ""; } catch (_) { return ""; } };
  const setToken = (t) => { try { t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY); } catch (_) {} };

  const post = (url, body) => {
    const headers = { "Content-Type": "application/json" };
    const token = getToken();
    if (token) headers["X-Admin-Token"] = token;
    return fetchJSON(url, {
      method: "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  };

  /* ------------------------------------------------------------------ live */

  const live = {
    mode: "live",
    status: () => fetchJSON("/api/providers/status", {}, 4000),
    events: (limit = 20) => fetchJSON(`/api/events?limit=${limit}`, {}, 4000),
    analyze: (product) => post("/api/analyze-product", product),
    chat: (messages, product) => post("/api/chat", { messages, product_context: product || null }),
    inject: (provider, faultType, extra = {}) =>
      post("/api/chaos/inject", { provider, fault_type: faultType, probability: 1, ...extra }),
    clearFault: (provider) =>
      post(provider ? `/api/chaos/clear?provider=${encodeURIComponent(provider)}` : "/api/chaos/clear"),
    reset: (provider) =>
      post(provider ? `/api/circuit-breaker/reset?provider=${encodeURIComponent(provider)}` : "/api/circuit-breaker/reset"),
    probe: (provider) => post(`/api/health-probe?provider=${encodeURIComponent(provider)}`),
  };

  /* ------------------------------------------------------------ simulation */

  function createSimulation() {
    const now = () => performance.now() / 1000 + simEpoch;
    const simEpoch = Date.now() / 1000 - performance.now() / 1000;
    const faults = {};
    const events = [];
    let eventSeq = 0;
    const breakers = {};
    PROVIDERS.forEach((p) => {
      breakers[p] = { state: "CLOSED", failures: 0, successes: 0, canary: 0, trip: 0, change: now() };
    });

    function move(p, to, reason) {
      const b = breakers[p];
      if (b.state === to) return;
      events.unshift({ id: `sim-${++eventSeq}`, provider: p, from_state: b.state, to_state: to, reason, ts: now() });
      events.length = Math.min(events.length, 200);
      b.state = to;
      b.change = now();
      b.successes = 0;
      b.canary = 0;
      if (to === "OPEN") b.trip = now();
      if (to === "CLOSED") b.failures = 0;
    }
    function refresh(p) {
      const b = breakers[p];
      if (b.state === "OPEN" && now() - b.trip >= RULES.cooldown) move(p, "HALF_OPEN", "cooldown_elapsed");
      return b.state;
    }
    function acquire(p) {
      const s = refresh(p);
      const b = breakers[p];
      if (s === "CLOSED") return { ok: true };
      if (s === "OPEN") return { ok: false, reason: "open", remaining: RULES.cooldown - (now() - b.trip) };
      if (b.canary < RULES.canaries) { b.canary += 1; return { ok: true }; }
      return { ok: false, reason: "canary_busy", remaining: 0 };
    }
    function success(p) {
      const s = refresh(p);
      const b = breakers[p];
      if (s === "HALF_OPEN") {
        b.canary = Math.max(0, b.canary - 1);
        b.successes += 1;
        if (b.successes >= RULES.successes) move(p, "CLOSED", "canaries_passed");
      } else if (s === "CLOSED") b.failures = 0;
    }
    function failure(p) {
      const s = refresh(p);
      const b = breakers[p];
      if (s === "CLOSED") {
        b.failures += 1;
        if (b.failures >= RULES.failures) move(p, "OPEN", "failure_threshold");
      } else if (s === "HALF_OPEN") move(p, "OPEN", "canary_failed");
    }
    const delay = (ms) => new Promise((r) => setTimeout(r, ms));

    async function route(task, answer) {
      const chain = CHAINS[task] || CHAINS.product_analysis;
      const history = [];
      const t0 = performance.now();
      for (let i = 0; i < chain.length; i++) {
        const p = chain[i];
        const next = chain[i + 1] || "exhausted";
        const gate = acquire(p);
        if (!gate.ok) {
          history.push(gate.reason === "canary_busy"
            ? `Provider '${p}' is recovering (HALF_OPEN) and its canary slot is taken. Skipping.`
            : `Provider '${p}' circuit is OPEN (cooldown: ${gate.remaining.toFixed(1)}s remaining). Skipping.`);
          continue;
        }
        const fault = faults[p] || faults.all;
        await delay(18 + Math.random() * 14);
        if (fault && fault.fault_type === "latency") await delay((fault.latency_seconds || 2) * 1000);
        if (fault && fault.fault_type !== "latency") {
          failure(p);
          const code = fault.fault_type === "rate_limit" ? 429 : fault.error_code || 500;
          history.push(`Provider '${p}' failed with ChaosSimulationError: [CHAOS-INJECTED] HTTP ${code}. Failing over to '${next}'.`);
          continue;
        }
        success(p);
        return {
          ...answer,
          provider_used: p,
          model_used: "shopsplain-rules-v1",
          simulated: p !== "mock",
          latency_ms: Math.round(performance.now() - t0),
          failover_occurred: history.length > 0,
          failover_history: history,
        };
      }
      const err = new Error(`All providers in chain ${JSON.stringify(chain)} exhausted.`);
      err.status = 503;
      throw err;
    }

    function offlineFor(product) {
      const demo = (window.SHOPSPLAIN_DEMO || []).find((d) => d.product.title === product.title);
      return demo ? demo.offline : {
        verdict: "Consider", score: 55, summary: "Simulation only has answers for the demo products.",
        pros: ["Connect a gateway to analyse any product"], cons: ["Offline preview"],
        deal_assessment: "Fair Price", fake_review_risk: "Low Risk",
        fake_review_rationale: "Not analysed in preview mode.", price_analysis: "Not analysed in preview mode.",
        better_alternatives: [],
      };
    }

    return {
      mode: "simulation",
      async status() {
        const cbs = {};
        PROVIDERS.forEach((p) => {
          const s = refresh(p);
          const b = breakers[p];
          cbs[p] = {
            provider: p, state: s, failure_count: b.failures, success_count: b.successes,
            threshold: RULES.failures, cooldown_seconds: RULES.cooldown, success_threshold: RULES.successes,
            half_open_inflight: b.canary, half_open_max_calls: RULES.canaries,
            time_until_half_open: s === "OPEN" ? Math.max(0, RULES.cooldown - (now() - b.trip)) : null,
            last_state_change: b.change, storage: "browser simulation",
          };
        });
        return {
          gateway_version: "preview", circuit_breakers: cbs, active_routing_rules: CHAINS,
          chaos_active: Object.keys(faults).length > 0, active_faults: Object.values(faults),
          providers_live: { openai: false, anthropic: false, gemini: false, groq: false, mock: true },
          providers_available: { openai: true, anthropic: true, gemini: true, groq: true, mock: true }, redis_connected: false,
        };
      },
      async events(limit = 20) { PROVIDERS.forEach(refresh); return events.slice(0, limit); },
      async analyze(product) { return route("product_analysis", offlineFor(product)); },
      async chat(messages, product) {
        const res = await route("chat", {});
        const o = product ? offlineFor(product) : null;
        return { ...res, reply: o ? `${o.summary} Score: ${o.score}/100.` : "Open a product to ask about it." };
      },
      async inject(provider, faultType, extra = {}) {
        if (faultType === "force_open") { move(provider, "OPEN", "forced"); return {}; }
        faults[provider || "all"] = { provider, fault_type: faultType, probability: 1, ...extra };
        return {};
      },
      async clearFault(provider) {
        if (provider) delete faults[provider];
        else Object.keys(faults).forEach((k) => delete faults[k]);
        return {};
      },
      async reset(provider) {
        (provider ? [provider] : PROVIDERS).forEach((p) => {
          move(p, "CLOSED", "manual_reset");
          Object.assign(breakers[p], { failures: 0, successes: 0, canary: 0 });
        });
        return {};
      },
      async probe(provider) {
        const before = refresh(provider);
        const fault = faults[provider] || faults.all;
        if (fault && fault.fault_type !== "latency") failure(provider); else success(provider);
        const after = refresh(provider);
        return { provider, probe_result: fault ? "failed" : "success", state_before: before, state_after: after,
                 healed: !fault && after === "CLOSED" };
      },
    };
  }

  /* ------------------------------------------------------------- connect */

  /* options.demo: the caller wants to break things (the landing page). If the live
     gateway has chaos switched off (a public deployment), use the simulation so the
     demo still works and nobody can break the real gateway. */
  async function connect(options = {}) {
    if (location.protocol === "file:") return Object.assign(createSimulation(), { reason: "offline" });
    try {
      const health = await fetchJSON("/health", {}, 2500);
      if (health && health.status === "healthy") {
        if (options.demo && health.chaos_enabled === false) {
          return Object.assign(createSimulation(), { reason: "public" });
        }
        return Object.assign(live, {
          chaosEnabled: health.chaos_enabled !== false,
          operatorLocked: Boolean(health.operator_locked),
          isLocal: /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname),
        });
      }
    } catch (_) { /* fall through to simulation */ }
    return Object.assign(createSimulation(), { reason: "offline" });
  }

  /* ------------------------------------------------------------- helpers */

  const ENGINE_NAMES = { openai: "OpenAI", anthropic: "Anthropic", gemini: "Gemini", mock: "Offline rules", groq: "Groq" };

  function describeEvent(e) {
    const name = ENGINE_NAMES[e.provider] || e.provider;
    switch (e.to_state) {
      case "OPEN":
        return e.reason === "canary_failed"
          ? { title: `${name} failed its test`, detail: "Back to resting. The next engine in line takes its questions." }
          : e.reason === "forced"
            ? { title: `${name} switched off by hand`, detail: "Its questions go to the next engine in line." }
            : { title: `${name} tripped after 3 failures`, detail: "ShopSplain stops asking it for a few seconds and reroutes." };
      case "HALF_OPEN":
        return { title: `${name} is being tested`, detail: "One question at a time goes through. Two good answers bring it back." };
      case "CLOSED":
        return e.reason === "manual_reset"
          ? { title: `${name} reset`, detail: "Counters cleared. It's back in rotation." }
          : { title: `${name} is back`, detail: "It passed its tests and is answering again." };
      default:
        return { title: `${name}: ${e.to_state}`, detail: e.reason || "" };
    }
  }

  window.ShopSplain = { connect, PROVIDERS, CHAINS, RULES, ENGINE_NAMES, describeEvent, getToken, setToken };
})();
