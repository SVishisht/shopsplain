/**
 * ShopSplain Background Service Worker
 * Handles message routing between content script and popup, caching recent product analyses.
 */

chrome.runtime.onInstalled.addListener(() => {
  console.log("[ShopSplain] Extension installed successfully.");
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.type === "SHOPSPLAIN_PRODUCT_EXTRACTED") {
    // Store latest detected product in local storage
    chrome.storage.local.set({ latestProduct: message.payload }, () => {
      chrome.action.setBadgeText({ text: "AI" });
      chrome.action.setBadgeBackgroundColor({ color: "#4f46e5" });
    });
    sendResponse({ received: true });
  }
  return true;
});
