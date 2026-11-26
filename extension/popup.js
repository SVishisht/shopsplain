const DEFAULT_GATEWAY = "http://localhost:8000";
let GATEWAY_BASE = DEFAULT_GATEWAY;
const ENGINE_NAMES = { openai: "OpenAI", anthropic: "Anthropic", gemini: "Gemini", groq: "Groq", mock: "Offline rules" };
const STATE_WORDS = { CLOSED: "Working", OPEN: "Resting", HALF_OPEN: "Testing" };

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k === "text") n.textContent = v; else n.setAttribute(k, v);
  }
  kids.flat().forEach((k) => k != null && n.append(k));
  return n;
}

let currentProduct = null;
let chatMessages = [];

// Demo presets for instant testing
const DEMO_PRESETS = {
  sony: {
    title: "Sony WH-1000XM5 Wireless Noise Canceling Headphones",
    price: 348.00,
    currency: "USD",
    original_price: 399.99,
    rating: 4.6,
    review_count: 8940,
    seller: "Sony Direct Store",
    features: [
      "Industry-leading noise cancellation optimized with Auto NC Optimizer",
      "Magnificent Sound with new Integrated Processor V1",
      "Crystal clear hands-free calling with 4 beamforming microphones",
      "Up to 30-hour battery life with 3-minute quick charging for 3 hours"
    ],
    reviews: [
      { rating: 5, title: "Incredible Silence", content: "These drown out transatlantic aircraft engine hum effortlessly.", verified_purchase: true },
      { rating: 4, title: "Plush comfort", content: "Super soft cushions, though case is larger than XM4.", verified_purchase: true }
    ]
  },
  macbook: {
    title: "Apple MacBook Pro 16\" (M3 Max, 36GB Unified Memory, 1TB SSD) - Space Black",
    price: 2999.00,
    currency: "USD",
    original_price: 3499.00,
    rating: 4.9,
    review_count: 1420,
    seller: "Apple Authorized Store",
    features: [
      "M3 Max chip with 14-core CPU and 30-core GPU for insane render speeds",
      "Liquid Retina XDR display with 1600 nits peak brightness",
      "Up to 22 hours of battery life with zero thermal throttling",
      "Six-speaker sound system with force-cancelling woofers"
    ],
    reviews: [
      { rating: 5, title: "Mobile workstation powerhouse", content: "Compiles massive rust codebases in seconds. Silent fans.", verified_purchase: true }
    ]
  },
  cheap_watch: {
    title: "Ultra FitWatch Pro - 24/7 ECG, Blood Sugar, GPS, Titanium Case (2026 Model)",
    price: 19.99,
    currency: "USD",
    original_price: 199.99,
    rating: 4.9,
    review_count: 45200,
    seller: "GlobalExpressShenzhen",
    features: [
      "FDA-grade non-invasive blood glucose and medical ECG sensor",
      "100% Titanium alloy casing with scratchproof diamond glass",
      "60-day battery standby with wireless charging"
    ],
    reviews: [
      { rating: 5, title: "Best item ever changed life", content: "Item arrived very fast wonderful amazing seller five star will buy 10 more.", verified_purchase: false },
      { rating: 5, title: "Best item ever changed life", content: "Item arrived very fast wonderful amazing seller five star will buy 10 more.", verified_purchase: false },
      { rating: 1, title: "Dangerous Fake", content: "Blood sugar readings are completely random numbers. Cheap plastic.", verified_purchase: true }
    ]
  }
};

// DOM References
const gatewayStatusPill = document.getElementById("gateway-status-pill");
const gatewayStatusText = document.getElementById("gateway-status-text");
const demoSelect = document.getElementById("demo-item-select");

const productTitle = document.getElementById("product-title");
const productPrice = document.getElementById("product-price");
const productRating = document.getElementById("product-rating");
const btnAnalyze = document.getElementById("btn-analyze");

const analysisLoading = document.getElementById("analysis-loading");
const analysisResults = document.getElementById("analysis-results");
const verdictText = document.getElementById("verdict-text");
const verdictSubtitle = document.getElementById("verdict-subtitle");
const scoreNumber = document.getElementById("score-number");
const radialProgress = document.getElementById("radial-progress");
const dealText = document.getElementById("deal-text");
const fakeReviewText = document.getElementById("fake-review-text");
const analysisSummary = document.getElementById("analysis-summary");
const prosList = document.getElementById("pros-list");
const consList = document.getElementById("cons-list");
const alternativesChips = document.getElementById("alternatives-chips");

const telemetryProvider = document.getElementById("telemetry-provider");
const telemetryLatency = document.getElementById("telemetry-latency");
const telemetryFailover = document.getElementById("telemetry-failover");

const chatContextName = document.getElementById("chat-context-name");
const chatHistory = document.getElementById("chat-history");
const chatInput = document.getElementById("chat-input");
const btnChatSend = document.getElementById("btn-chat-send");

const cbCardsGrid = document.getElementById("cb-cards-grid");
const chaosLog = document.getElementById("chaos-log");

// Tab Navigation
document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-pane").forEach(p => p.classList.remove("active"));

    btn.classList.add("active");
    const targetPaneId = btn.getAttribute("data-tab");
    document.getElementById(targetPaneId).classList.add("active");

    if (targetPaneId === "tab-gateway") {
      refreshGatewayStatus();
    }
  });
});

// Demo Selector Change
demoSelect.addEventListener("change", (e) => {
  const val = e.target.value;
  if (val === "active") {
    detectProductFromPage();
  } else if (DEMO_PRESETS[val]) {
    setProduct(DEMO_PRESETS[val]);
    analyzeProduct();
  }
});

// Check Gateway Health
async function checkGatewayHealth() {
  try {
    const res = await fetch(`${GATEWAY_BASE}/health`, { method: "GET" });
    if (res.ok) {
      const data = await res.json();
      gatewayStatusPill.className = "status-pill online";
      gatewayStatusText.innerText = data.redis_connected ? "Gateway online" : "Online, no Redis";
      return true;
    }
  } catch (e) {
    gatewayStatusPill.className = "status-pill offline";
    gatewayStatusText.innerText = "Gateway offline";
  }
  return false;
}

// Product Detection
function detectProductFromPage() {
  const fallback = () => { demoSelect.value = "sony"; setProduct(DEMO_PRESETS.sony); analyzeProduct(); };
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    const tab = tabs && tabs[0];
    if (!tab || tab.id == null) return fallback();
    chrome.tabs.sendMessage(tab.id, { action: "GET_PRODUCT_DATA" }, (response) => {
      if (chrome.runtime.lastError || !response || !response.data || !response.data.title) return fallback();
      setProduct(response.data);
      analyzeProduct();
    });
  });
}

function setProduct(product) {
  currentProduct = product;
  productTitle.innerText = product.title || "Detected Product";
  productPrice.innerText = product.price != null
    ? new Intl.NumberFormat(undefined, { style: "currency", currency: product.currency || "USD" }).format(product.price)
    : "No price found";
  productRating.innerText = product.rating ? `${product.rating} ★ (${product.review_count || 0})` : "Rating N/A";
  chatContextName.innerText = product.title ? product.title.substring(0, 40) + "..." : "Product";
}

// Run AI Product Analysis
async function analyzeProduct() {
  if (!currentProduct) return;

  btnAnalyze.disabled = true;
  analysisLoading.classList.remove("hidden");
  analysisResults.classList.add("hidden");

  try {
    const res = await fetch(`${GATEWAY_BASE}/api/analyze-product`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(currentProduct)
    });

    if (!res.ok) throw new Error(`HTTP ${res.status}: ${res.statusText}`);
    const data = await res.json();
    renderAnalysis(data);
  } catch (err) {
    // Clear everything from the last verdict so nothing stale is shown.
    verdictText.innerText = "Offline";
    verdictText.style.color = "";
    verdictSubtitle.innerText = "No verdict without a gateway";
    scoreNumber.innerText = "–";
    radialProgress.style.strokeDashoffset = 188.5;
    dealText.innerText = "–";
    fakeReviewText.innerText = "–";
    prosList.replaceChildren();
    consList.replaceChildren();
    telemetryProvider.innerText = "–";
    telemetryLatency.innerText = "–";
    telemetryFailover.innerText = "–";
    analysisSummary.innerText = `Couldn't reach the gateway at ${GATEWAY_BASE}. Start it with "docker compose up -d", or set its address on the Gateway tab.`;
    analysisResults.classList.remove("hidden");
  } finally {
    btnAnalyze.disabled = false;
    analysisLoading.classList.add("hidden");
  }
}

function renderAnalysis(data) {
  verdictText.innerText = data.verdict;
  scoreNumber.innerText = data.score;
  dealText.innerText = data.deal_assessment;
  fakeReviewText.innerText = data.fake_review_risk;
  analysisSummary.innerText = data.summary;

  // Subtitle based on verdict
  if (data.verdict === "Strong Buy") {
    verdictSubtitle.innerText = "Highly recommended, top-tier value & sentiment";
  } else if (data.verdict === "Consider") {
    verdictSubtitle.innerText = "Solid performance with standard trade-offs";
  } else if (data.verdict === "Caution") {
    verdictSubtitle.innerText = "Inspect complaints and return policies carefully";
  } else {
    verdictSubtitle.innerText = "High risk of dissatisfaction or misleading claims";
  }

  // Update Radial Dial (Circumference = 2 * PI * 30 ≈ 188.5)
  const circumference = 188.5;
  const offset = circumference - (data.score / 100) * circumference;
  radialProgress.style.strokeDashoffset = offset;

  const tone = data.score >= 80 ? "#7be0c3" : data.score >= 55 ? "#ffc145" : "#ff5a4e";
  radialProgress.style.stroke = tone;
  verdictText.style.color = tone;

  // Pros & cons (model output is untrusted: textContent only)
  prosList.replaceChildren(...(data.pros || []).map((t) => el("li", { text: t })));
  consList.replaceChildren(...(data.cons || []).map((t) => el("li", { text: t })));

  const alts = data.better_alternatives || [];
  alternativesChips.replaceChildren(...alts.map((t) => el("span", { class: "alt-chip", text: t })));
  document.getElementById("alternatives-card").hidden = alts.length === 0;

  // Telemetry
  const engine = ENGINE_NAMES[data.provider_used] || data.provider_used;
  telemetryProvider.innerText = data.simulated ? `${engine} (offline rules)` : `${engine}`;
  telemetryProvider.title = data.simulated
    ? "No API key for this engine, so the offline rules engine answered in its place."
    : data.model_used;
  telemetryLatency.innerText = `${Math.round(data.latency_ms)} ms`;

  if (data.failover_occurred) {
    telemetryFailover.className = "t-value warn";
    telemetryFailover.innerText = `Skipped ${data.failover_history.length}`;
    telemetryFailover.title = data.failover_history.join("\n");
  } else {
    telemetryFailover.className = "t-value ok";
    telemetryFailover.innerText = "First choice";
    telemetryFailover.title = "";
  }

  analysisResults.classList.remove("hidden");
}

btnAnalyze.addEventListener("click", analyzeProduct);

// Chat Assistant
async function sendChatMessage(customText = null) {
  const text = customText || chatInput.value.trim();
  if (!text) return;

  if (!customText) chatInput.value = "";
  appendChatBubble("user", text);
  chatMessages.push({ role: "user", content: text });

  try {
    const res = await fetch(`${GATEWAY_BASE}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        messages: chatMessages,
        product_context: currentProduct
      })
    });

    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    appendChatBubble("assistant", data.simulated ? `${data.reply}\n\n(Offline rules engine)` : data.reply);
    chatMessages.push({ role: "assistant", content: data.reply });
  } catch (err) {
    appendChatBubble("assistant", `Couldn't reach the gateway (${err.message}). Is it running?`);
  }
}

function appendChatBubble(role, content) {
  const bubble = document.createElement("div");
  bubble.className = `chat-bubble ${role}`;
  bubble.innerText = content;
  chatHistory.appendChild(bubble);
  chatHistory.scrollTop = chatHistory.scrollHeight;
}

btnChatSend.addEventListener("click", () => sendChatMessage());
chatInput.addEventListener("keydown", e => {
  if (e.key === "Enter") sendChatMessage();
});

// Clickable Quick Prompts
document.querySelectorAll(".prompt-chip").forEach(chip => {
  chip.addEventListener("click", () => {
    const query = chip.getAttribute("data-query");
    sendChatMessage(query);
  });
});

// Gateway Status Matrix
async function refreshGatewayStatus() {
  try {
    const res = await fetch(`${GATEWAY_BASE}/api/providers/status`);
    if (!res.ok) return;
    const data = await res.json();

    cbCardsGrid.replaceChildren(...Object.entries(data.circuit_breakers).map(([provider, cb]) => {
      const stats = el("div", { class: "cb-unit-stats" },
        el("span", { text: cb.state === "CLOSED" ? `Failures ${cb.failure_count} of ${cb.threshold}` : cb.state === "OPEN"
          ? `Resting, ${Math.ceil(cb.time_until_half_open || 0)}s left`
          : `Test passes ${cb.success_count} of ${cb.success_threshold || 2}` }));
      return el("div", { class: "cb-unit" },
        el("div", { class: "cb-unit-header" },
          el("span", { class: "cb-name", text: ENGINE_NAMES[provider] || provider }),
          el("span", { class: `cb-state-badge ${cb.state.toLowerCase()}`, text: STATE_WORDS[cb.state] || cb.state })),
        stats);
    }));
  } catch (e) {
    console.warn("Provider status check error:", e);
  }
}

function logChaos(text, type = "info") {
  const line = document.createElement("div");
  line.className = `c-line ${type}`;
  const time = new Date().toTimeString().split(" ")[0];
  line.innerText = `[${time}] ${text}`;
  chaosLog.appendChild(line);
  chaosLog.scrollTop = chaosLog.scrollHeight;
}

// Chaos Buttons
document.getElementById("chaos-500").addEventListener("click", async () => {
  logChaos("Injecting 500 Outage on primary provider 'openai'...", "warn");
  await fetch(`${GATEWAY_BASE}/api/chaos/inject`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider: "openai",
      fault_type: "error",
      error_code: 500,
      probability: 1.0
    })
  });
  logChaos("Active! Next request will trigger automatic failover.", "err");
  refreshGatewayStatus();
});

document.getElementById("chaos-429").addEventListener("click", async () => {
  logChaos("Injecting 429 Rate Limit on 'openai'...", "warn");
  await fetch(`${GATEWAY_BASE}/api/chaos/inject`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider: "openai",
      fault_type: "rate_limit",
      probability: 1.0
    })
  });
  logChaos("429 Rate Limit injected.", "warn");
  refreshGatewayStatus();
});

document.getElementById("chaos-trip").addEventListener("click", async () => {
  logChaos("Force tripping 'openai' circuit to OPEN...", "err");
  await fetch(`${GATEWAY_BASE}/api/chaos/inject`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider: "openai",
      fault_type: "force_open"
    })
  });
  logChaos("OpenAI circuit is OPEN. Instant failover active.", "err");
  refreshGatewayStatus();
});

document.getElementById("chaos-probe").addEventListener("click", async () => {
  logChaos("Sending health-probe canary request to 'openai'...", "info");
  const res = await fetch(`${GATEWAY_BASE}/api/health-probe?provider=openai`, { method: "POST" });
  const data = await res.json();
  logChaos(`Probe Result: ${data.probe_result} (${data.state_before} -> ${data.state_after})`, data.healed ? "succ" : "info");
  refreshGatewayStatus();
});

document.getElementById("chaos-clear").addEventListener("click", async () => {
  await fetch(`${GATEWAY_BASE}/api/chaos/clear`, { method: "POST" });
  logChaos("Cleared all active chaos faults.", "succ");
  refreshGatewayStatus();
});

document.getElementById("cb-reset").addEventListener("click", async () => {
  await fetch(`${GATEWAY_BASE}/api/circuit-breaker/reset`, { method: "POST" });
  logChaos("Reset all circuit breakers to CLOSED.", "succ");
  refreshGatewayStatus();
});

// Periodic background polling
setInterval(() => {
  checkGatewayHealth();
  if (document.getElementById("tab-gateway").classList.contains("active")) {
    refreshGatewayStatus();
  }
}, 3000);

// Gateway address setting
const gatewayForm = document.getElementById("gateway-form");
const gatewayInput = document.getElementById("gateway-url");
gatewayForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  let url;
  try { url = new URL(gatewayInput.value.trim() || DEFAULT_GATEWAY); }
  catch (_) { logChaos("That isn't a valid address.", "err"); return; }
  const origin = url.origin;
  const isDefault = /^http:\/\/(localhost|127\.0\.0\.1):8000$/.test(origin);
  if (!isDefault) {
    // Other hosts need an extra permission, granted once by the user.
    const granted = await chrome.permissions.request({ origins: [`${origin}/*`] });
    if (!granted) { logChaos(`Permission to reach ${origin} was not granted.`, "err"); return; }
  }
  await chrome.storage.sync.set({ gatewayUrl: origin });
  applyGateway(origin);
  logChaos(`Gateway set to ${origin}.`, "succ");
  checkGatewayHealth();
});

function applyGateway(origin) {
  GATEWAY_BASE = origin;
  gatewayInput.value = origin;
  document.getElementById("open-dashboard").href = `${origin}/dashboard`;
}

// Assistant settings (read by content.js on each product page)
const buddyEnabled = document.getElementById("buddy-enabled");
const buddySound = document.getElementById("buddy-sound");
const buddyUnhide = document.getElementById("buddy-unhide");
async function loadAssistantSettings() {
  const { buddyEnabled: on = true, buddySound: sound = false, hiddenSites = [] } =
    await chrome.storage.sync.get(["buddyEnabled", "buddySound", "hiddenSites"]);
  buddyEnabled.checked = on;
  buddySound.checked = sound;
  buddyUnhide.hidden = hiddenSites.length === 0;
  buddyUnhide.textContent = `Show it again on ${hiddenSites.length} hidden site${hiddenSites.length === 1 ? "" : "s"}`;
}
buddyEnabled.addEventListener("change", () => chrome.storage.sync.set({ buddyEnabled: buddyEnabled.checked }));
buddySound.addEventListener("change", () => chrome.storage.sync.set({ buddySound: buddySound.checked }));
buddyUnhide.addEventListener("click", async () => {
  await chrome.storage.sync.set({ hiddenSites: [] });
  loadAssistantSettings();
});
loadAssistantSettings();

// Initialize on open
(async () => {
  const { gatewayUrl } = await chrome.storage.sync.get("gatewayUrl");
  applyGateway(gatewayUrl || DEFAULT_GATEWAY);
  await checkGatewayHealth();
  detectProductFromPage();
})();
