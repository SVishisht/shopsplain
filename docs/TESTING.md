# Testing ShopSplain

| What | How | Where it runs |
| :--- | :--- | :--- |
| Unit and integration tests | `pytest -q` (77 tests, no network or keys) | Locally and in CI |
| Full Docker stack | `docker compose up -d --build && ./scripts/smoke_test.sh` | Locally and in CI (`docker-compose` job) |
| Breaker races | `tests/test_distributed_breaker.py`, including two tests that add 20 ms of Redis latency | Locally and in CI |
| Extension on real shops | Manual checklist below | Your Chrome |

## Smoke test

`scripts/smoke_test.sh` checks a running stack end to end: health and Redis connection, every page, an analysis, failover while OpenAI returns 500s, the breaker tripping to OPEN in Redis, healing through two probes, the event stream, the Prometheus metric, and that Prometheus is scraping the gateway. Point it elsewhere with `BASE=... PROM=...`.

## Why the race tests add latency

On a local Redis the gap between the old breaker's read and its write was microseconds, so six racing processes never collided. Across a network the gap is milliseconds. With 20 ms of simulated latency the pre-Lua breaker recorded the same CLOSED → OPEN trip twice in 5 of 5 runs, and let all 6 of 6 concurrent requests through to a recovering provider. The Lua breaker records one trip and admits one canary.

## Extension on real shops

Retail sites can't be tested automatically (they block bots and change often), so this part is manual. Load the extension (`chrome://extensions` → Developer mode → Load unpacked → `extension/`), start the gateway, then for each page:

1. Check the assistant pops up bottom-right and greets you. It should *not* appear on a search results page or the shop's home page.
2. Open the popup, choose **This page**, and check the title, price and rating match the page.
3. Click **Check it**: he should wag his finger, then show a verdict. Try a quick question, drag him somewhere else, and check the shop's own layout isn't disturbed.
4. In DevTools → Console, filter for `ShopSplain` and look for errors.

| Shop | Page | Tag shows | Title / price / rating right | Reviews picked up | Notes |
| :--- | :--- | :---: | :---: | :---: | :--- |
| Amazon | a product page with reviews | | | | |
| Amazon | search results (tag should not show) | | | | |
| Walmart | a product page | | | | |
| eBay | a listing | | | | |
| Best Buy | a product page | | | | |
| A Shopify store | any product (uses schema.org data) | | | | |

When a field comes out wrong, save the page (Cmd+S, "Webpage, HTML only") and open an issue with it: the fix goes in `extractProductData()` in `extension/content.js`, and the saved page can become a test fixture.
