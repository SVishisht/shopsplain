/**
 * ShopSplain service worker.
 *
 * All calls to the gateway go through here. A content script running on a shop's
 * page can't reliably call http://localhost (mixed content and Chrome's
 * private-network rules block it), but the extension's service worker can, thanks
 * to the host_permissions in manifest.json.
 */

const DEFAULT_GATEWAY = "http://localhost:8000";

async function gatewayBase() {
  const { gatewayUrl } = await chrome.storage.sync.get("gatewayUrl");
  return (gatewayUrl || DEFAULT_GATEWAY).replace(/\/+$/, "");
}

async function callGateway(path, method = "GET", body) {
  const base = await gatewayBase();
  const res = await fetch(`${base}${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Gateway returned ${res.status}`);
  return data;
}

chrome.runtime.onInstalled.addListener(() => {
  console.log("[ShopSplain] Extension installed.");
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.type === "SHOPSPLAIN_PRODUCT_EXTRACTED") {
    chrome.storage.local.set({ latestProduct: message.payload }, () => {
      if (sender.tab && sender.tab.id != null) {
        chrome.action.setBadgeText({ tabId: sender.tab.id, text: "1" });
        chrome.action.setBadgeBackgroundColor({ tabId: sender.tab.id, color: "#1b1640" });
      }
    });
    sendResponse({ received: true });
    return false;
  }

  if (message.type === "SHOPSPLAIN_API") {
    // Only these gateway routes may be called from content scripts.
    const allowed = ["/api/analyze-product", "/api/chat", "/health"];
    if (!allowed.includes(message.path)) {
      sendResponse({ ok: false, error: "Route not allowed" });
      return false;
    }
    callGateway(message.path, message.method || "GET", message.body)
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true; // async response
  }
  return false;
});
