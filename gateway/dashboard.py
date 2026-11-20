def get_dashboard_html() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>ShopSplain Gateway Dashboard</title>
  <style>
    :root {
      --bg: #090d16;
      --surface: #111827;
      --card: #1f293d;
      --card-hover: #27354f;
      --border: rgba(255, 255, 255, 0.08);
      --indigo: #6366f1;
      --emerald: #10b981;
      --amber: #f59e0b;
      --rose: #f43f5e;
      --text: #f8fafc;
      --muted: #94a3b8;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      padding: 24px;
      line-height: 1.5;
    }
    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 24px;
      padding-bottom: 16px;
      border-bottom: 1px solid var(--border);
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .brand h1 { font-size: 22px; font-weight: 800; }
    .brand-badge {
      background: rgba(99, 102, 241, 0.15);
      color: #818cf8;
      padding: 4px 10px;
      border-radius: 9999px;
      font-size: 11px;
      font-weight: 700;
    }
    .top-links { display: flex; gap: 10px; }
    .top-link {
      background: var(--surface);
      border: 1px solid var(--border);
      color: #cbd5e1;
      padding: 6px 14px;
      border-radius: 6px;
      text-decoration: none;
      font-size: 12px;
      font-weight: 600;
      transition: all 0.2s;
    }
    .top-link:hover { background: var(--card); color: white; }
    
    .grid-container {
      display: grid;
      grid-template-columns: 1.2fr 1fr;
      gap: 20px;
    }
    .panel {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 20px;
    }
    .panel-title {
      font-size: 14px;
      font-weight: 700;
      color: #cbd5e1;
      margin-bottom: 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .product-select-row {
      display: flex;
      gap: 8px;
      margin-bottom: 14px;
    }
    .btn-preset {
      background: var(--card);
      border: 1px solid var(--border);
      color: #cbd5e1;
      padding: 8px 12px;
      border-radius: 8px;
      font-size: 12px;
      cursor: pointer;
      font-weight: 600;
    }
    .btn-preset.active { background: var(--indigo); color: white; border-color: var(--indigo); }
    .analyze-btn {
      width: 100%;
      background: linear-gradient(135deg, #4f46e5 0%, #6366f1 100%);
      color: white;
      border: none;
      border-radius: 8px;
      padding: 12px;
      font-size: 14px;
      font-weight: 700;
      cursor: pointer;
      margin-bottom: 16px;
    }

    /* Scorecard Display */
    .score-hero {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 14px;
    }
    .verdict-tag { font-size: 22px; font-weight: 800; color: #38bdf8; }
    .score-num { font-size: 28px; font-weight: 800; color: var(--emerald); }

    .badges-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }
    .badge-box { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
    .b-label { font-size: 10px; color: var(--muted); text-transform: uppercase; font-weight: 700; display: block; }
    .b-val { font-size: 13px; font-weight: 700; color: white; }

    .pros-cons-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }
    .col-box { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 12px; }
    .col-box h4 { font-size: 12px; margin-bottom: 6px; }
    .col-box.pros h4 { color: #34d399; }
    .col-box.cons h4 { color: #fb7185; }
    .col-box ul { padding-left: 16px; font-size: 11px; color: #cbd5e1; }
    .col-box li { margin-bottom: 4px; }

    /* Circuit Breaker Matrix */
    .cb-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 16px; }
    .cb-item { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 12px; }
    .cb-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
    .cb-tag { font-size: 10px; font-weight: 700; padding: 2px 8px; border-radius: 4px; }
    .cb-tag.closed { background: rgba(16, 185, 129, 0.15); color: #34d399; }
    .cb-tag.half_open { background: rgba(245, 158, 11, 0.15); color: #fbbf24; }
    .cb-tag.open { background: rgba(244, 63, 94, 0.15); color: #fb7185; }

    .chaos-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 14px; }
    .c-btn { padding: 10px; border-radius: 6px; border: none; font-size: 11px; font-weight: 700; cursor: pointer; text-align: left; }
    .btn-danger { background: rgba(244, 63, 94, 0.15); color: #fb7185; border: 1px solid rgba(244, 63, 94, 0.3); }
    .btn-amber { background: rgba(245, 158, 11, 0.15); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.3); }
    .btn-emerald { background: rgba(16, 185, 129, 0.15); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.3); }
    .btn-secondary { background: var(--card); color: #cbd5e1; border: 1px solid var(--border); }

    .console { background: #05080f; border: 1px solid var(--border); border-radius: 8px; padding: 10px; font-family: monospace; font-size: 11px; max-height: 120px; overflow-y: auto; }
    .c-line { margin-bottom: 2px; }
    .c-line.warn { color: #fbbf24; }
    .c-line.err { color: #fb7185; }
    .c-line.succ { color: #34d399; }

    .telemetry { background: #06090f; border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; font-size: 11px; display: flex; justify-content: space-between; }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span style="font-size:26px;">🛍️</span>
      <div>
        <h1>ShopSplain AI Gateway</h1>
        <span class="brand-badge">Self-Healing LLM Gateway & Shopping Assistant</span>
      </div>
    </div>
    <div class="top-links">
      <a href="/docs" target="_blank" class="top-link">OpenAPI Docs ↗</a>
      <a href="/metrics" target="_blank" class="top-link">Prometheus Metrics ↗</a>
    </div>
  </header>

  <div class="grid-container">
    <!-- LEFT PANEL: Shopping Assistant -->
    <div class="panel">
      <div class="panel-title">
        <span>🛒 AI Product Analysis Playground</span>
        <span style="color:var(--muted); font-size:11px;">Rules-Based Routing</span>
      </div>

      <div class="product-select-row">
        <button class="btn-preset active" onclick="selectProduct('sony')">🎧 Sony WH-1000XM5</button>
        <button class="btn-preset" onclick="selectProduct('macbook')">💻 MacBook Pro 16" M3 Max</button>
        <button class="btn-preset" onclick="selectProduct('cheap_watch')">⌚ Ultra FitWatch (Fake Reviews)</button>
      </div>

      <button class="analyze-btn" id="btn-run" onclick="runAnalysis()">✨ Run Shopping Analysis</button>

      <div id="results-area">
        <div class="score-hero">
          <div>
            <div style="font-size:11px; color:var(--muted); text-transform:uppercase; font-weight:700;">Verdict</div>
            <div class="verdict-tag" id="r-verdict">Consider</div>
          </div>
          <div style="text-align:right;">
            <div style="font-size:11px; color:var(--muted); text-transform:uppercase; font-weight:700;">Recommendation Score</div>
            <div class="score-num"><span id="r-score">78</span><span style="font-size:14px; color:var(--muted);">/100</span></div>
          </div>
        </div>

        <div class="badges-row">
          <div class="badge-box">
            <span class="b-label">Deal Sanity</span>
            <span class="b-val" id="r-deal">Fair Price</span>
          </div>
          <div class="badge-box">
            <span class="b-label">Review Trust</span>
            <span class="b-val" id="r-fake">Low Risk</span>
          </div>
        </div>

        <div class="badge-box" style="margin-bottom:14px;">
          <span class="b-label">Executive Summary</span>
          <p id="r-summary" style="font-size:12px; color:#e2e8f0; margin-top:4px;">Solid build and strong feature set for the price category, though warranty support has mixed feedback.</p>
        </div>

        <div class="pros-cons-grid">
          <div class="col-box pros">
            <h4>👍 Key Pros</h4>
            <ul id="r-pros">
              <li>Excellent price-to-performance ratio</li>
              <li>Durable physical build and verified materials</li>
            </ul>
          </div>
          <div class="col-box cons">
            <h4>👎 Watchouts</h4>
            <ul id="r-cons">
              <li>Customer service response time can be slow</li>
              <li>Companion software occasionally disconnects</li>
            </ul>
          </div>
        </div>

        <div class="telemetry">
          <span>Active Provider: <strong id="t-provider" style="color:#a5b4fc;">openai</strong></span>
          <span>Latency: <strong id="t-latency" style="color:#a5b4fc;">21 ms</strong></span>
          <span>Failover: <strong id="t-failover" style="color:#34d399;">None (Primary Healthy)</strong></span>
        </div>
      </div>
    </div>

    <!-- RIGHT PANEL: Gateway & Chaos Matrix -->
    <div class="panel">
      <div class="panel-title">
        <span>⚡ Gateway Health & Circuit Breakers</span>
        <span id="gateway-mode-pill" style="color:#34d399; font-size:11px;">● Online (Self-Healing)</span>
      </div>

      <div class="cb-grid" id="cb-container">
        <!-- Populated via JS -->
      </div>

      <div class="panel-title" style="margin-top:10px;">
        <span>🧪 Chaos Testing Console</span>
        <span style="color:var(--muted); font-size:11px;">Fault Injection</span>
      </div>

      <div class="chaos-grid">
        <button class="c-btn btn-danger" onclick="injectChaos('error', 500)">💥 Inject 500 Outage (OpenAI)</button>
        <button class="c-btn btn-amber" onclick="injectChaos('rate_limit', 429)">⏱️ Inject 429 Rate Limit</button>
        <button class="c-btn btn-danger" onclick="forceTrip()">⚡ Force Trip Primary Breaker</button>
        <button class="c-btn btn-emerald" onclick="runProbe()">🩺 Health Probe Recovery</button>
        <button class="c-btn btn-secondary" onclick="clearChaos()">🧹 Clear All Chaos Faults</button>
        <button class="c-btn btn-secondary" onclick="resetBreakers()">🔄 Reset All Breakers</button>
      </div>

      <div class="console" id="chaos-console">
        <div class="c-line">[00:00:00] Self-healing router ready. Circuit states: CLOSED.</div>
      </div>
    </div>
  </div>

  <script>
    const PRESETS = {
      sony: {
        title: "Sony WH-1000XM5 Wireless Noise Canceling Headphones",
        price: 348.0,
        currency: "USD",
        rating: 4.6,
        review_count: 8940,
        features: ["Active Noise Canceling", "30-hr battery", "Integrated V1 Processor"]
      },
      macbook: {
        title: "Apple MacBook Pro 16\\" (M3 Max, 36GB Memory, 1TB SSD) - Space Black",
        price: 2999.0,
        currency: "USD",
        rating: 4.9,
        review_count: 1420,
        features: ["M3 Max 14-core CPU", "Liquid Retina XDR", "22h battery life"]
      },
      cheap_watch: {
        title: "Ultra FitWatch Pro - 24/7 ECG, Blood Sugar, GPS, Titanium Case",
        price: 19.99,
        currency: "USD",
        rating: 4.9,
        review_count: 45200,
        features: ["Non-invasive blood glucose", "Titanium casing", "60-day standby"]
      }
    };

    let activeProductKey = "sony";

    function selectProduct(key) {
      activeProductKey = key;
      document.querySelectorAll(".btn-preset").forEach(b => b.classList.remove("active"));
      event.target.classList.add("active");
      runAnalysis();
    }

    async function runAnalysis() {
      const p = PRESETS[activeProductKey];
      document.getElementById("btn-run").innerText = "⏳ Routing through Gateway...";

      try {
        const res = await fetch("/api/analyze-product", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(p)
        });
        const d = await res.json();

        document.getElementById("r-verdict").innerText = d.verdict;
        document.getElementById("r-score").innerText = d.score;
        document.getElementById("r-deal").innerText = d.deal_assessment;
        document.getElementById("r-fake").innerText = d.fake_review_risk;
        document.getElementById("r-summary").innerText = d.summary;

        document.getElementById("r-pros").innerHTML = (d.pros || []).map(x => `<li>${x}</li>`).join("");
        document.getElementById("r-cons").innerHTML = (d.cons || []).map(x => `<li>${x}</li>`).join("");

        document.getElementById("t-provider").innerText = d.provider_used + " (" + d.model_used + ")";
        document.getElementById("t-latency").innerText = d.latency_ms + " ms";

        const failoverEl = document.getElementById("t-failover");
        if (d.failover_occurred) {
          failoverEl.style.color = "#fbbf24";
          failoverEl.innerText = "YES (" + d.failover_history.length + " hop)";
          logConsole("Failover triggered! Routed to " + d.provider_used, "warn");
        } else {
          failoverEl.style.color = "#34d399";
          failoverEl.innerText = "None (Primary Healthy)";
        }
      } catch (err) {
        logConsole("Analysis error: " + err.message, "err");
      } finally {
        document.getElementById("btn-run").innerText = "✨ Run Shopping Analysis";
        updateStatus();
      }
    }

    async function updateStatus() {
      try {
        const res = await fetch("/api/providers/status");
        const data = await res.json();
        const container = document.getElementById("cb-container");
        container.innerHTML = "";

        for (const [provider, cb] of Object.entries(data.circuit_breakers)) {
          const item = document.createElement("div");
          item.className = "cb-item";
          const tagClass = cb.state.toLowerCase();
          item.innerHTML = `
            <div class="cb-top">
              <strong style="text-transform:capitalize;">${provider}</strong>
              <span class="cb-tag ${tagClass}">${cb.state}</span>
            </div>
            <div style="font-size:10px; color:var(--muted);">
              Failures: <strong>${cb.failure_count}/${cb.threshold}</strong> | Canary: <strong>${cb.success_count}</strong>
              ${cb.time_until_half_open ? `<br><span style="color:#fbbf24">Cooldown: ${cb.time_until_half_open.toFixed(1)}s</span>` : ''}
            </div>
          `;
          container.appendChild(item);
        }
      } catch (e) {}
    }

    function logConsole(msg, type="info") {
      const c = document.getElementById("chaos-console");
      const line = document.createElement("div");
      line.className = "c-line " + type;
      const t = new Date().toTimeString().split(" ")[0];
      line.innerText = `[${t}] ${msg}`;
      c.appendChild(line);
      c.scrollTop = c.scrollHeight;
    }

    async function injectChaos(faultType, code) {
      logConsole(`Injecting ${faultType} (${code}) on 'openai'...`, "warn");
      await fetch("/api/chaos/inject", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: "openai", fault_type: faultType, error_code: code, probability: 1.0 })
      });
      logConsole("Active! Next request will automatically failover to secondary.", "err");
      updateStatus();
    }

    async function forceTrip() {
      logConsole("Force tripping 'openai' breaker to OPEN...", "err");
      await fetch("/api/chaos/inject", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: "openai", fault_type: "force_open" })
      });
      updateStatus();
    }

    async function runProbe() {
      logConsole("Triggering canary health probe check on 'openai'...", "info");
      const res = await fetch("/api/health-probe?provider=openai", { method: "POST" });
      const d = await res.json();
      logConsole(`Probe completed: ${d.probe_result} (${d.state_before} -> ${d.state_after})`, d.healed ? "succ" : "info");
      updateStatus();
    }

    async function clearChaos() {
      await fetch("/api/chaos/clear", { method: "POST" });
      logConsole("Cleared all chaos faults.", "succ");
      updateStatus();
    }

    async function resetBreakers() {
      await fetch("/api/circuit-breaker/reset", { method: "POST" });
      logConsole("Reset all circuit breakers to CLOSED.", "succ");
      updateStatus();
    }

    setInterval(updateStatus, 3000);
    updateStatus();
  </script>
</body>
</html>
"""
