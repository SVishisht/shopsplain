# ShopSplain

**Should you buy it?** ShopSplain reads the product page you're on (the price, the reviews, the small print) and tells you in one line whether to buy it, wait, or walk away.

It gets that answer from a chain of AI engines (OpenAI, Anthropic, Gemini, Groq) through a self-healing gateway, with an offline rules engine as the last resort. When one engine fails, the request moves to the next one, and a Redis-backed circuit breaker stops sending traffic to the broken engine until it has proved it's healthy again.

![ShopSplain landing page: a verdict receipt for Sony headphones, printed by Anthropic after OpenAI failed](docs/screenshots/landing.png)

## Try it in two minutes

```bash
cp .env.example .env            # optional: add API keys for live AI answers
docker compose up -d --build    # gateway + Redis + Prometheus
```

Then open:

| Page | What it's for |
| :--- | :--- |
| <http://localhost:8000/> | The landing page. Pull the plug on any AI engine and print a verdict to watch it reroute. |
| <http://localhost:8000/dashboard> | Operator console: every breaker, fault injection, health probes, a traffic generator and an event timeline. |
| <http://localhost:8000/demo-store> | A pretend shop with three products, for trying the Chrome extension. |
| <http://localhost:8000/docs> | Interactive API reference. |
| <http://localhost:8000/metrics> | Prometheus metrics (Prometheus itself runs on <http://localhost:9090>). |

No API keys? Everything still works. Engines without a key are answered by the **offline rules engine**, and every response says so (`"simulated": true`), so nothing passes off rules-engine output as an LLM's. Once you add even one key, engines without keys are skipped instead, so requests reach the real one.

**Free keys:** Gemini ([Google AI Studio](https://aistudio.google.com/apikey)) and Groq ([console.groq.com/keys](https://console.groq.com/keys)) both have free tiers that are enough for this project. Put them in `.env` as `GEMINI_API_KEY` and `GROQ_API_KEY`.

Without Docker:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn gateway.main:app --port 8000      # uses Redis on localhost:6379 if it's running, in-memory breakers if not
```

## The Chrome extension

1. Open `chrome://extensions`, switch on **Developer mode**, choose **Load unpacked** and select the `extension/` folder.
2. Visit a product page (Amazon, Walmart, eBay, Best Buy, or any shop that publishes schema.org product data), or the [demo store](http://localhost:8000/demo-store).
3. **Splain**, a small pixel-art nerd, pops up in the corner and offers to check the listing. He's the "um, actually" friend you bring shopping: pedantic about numbers, suspicious of fake reviews, always on your side. His verdicts stay plain; the personality lives in one line under each verdict and in his chat answers. See [docs/ASSISTANT.md](docs/ASSISTANT.md) for his character sheet.

![The assistant on the demo store: a pixel-art nerd with a raised finger, next to a verdict for Sony headphones](docs/screenshots/extension.png)

What it does:

- **Greets you once per page** with something specific to the listing ("87% off? I have questions."), then waits quietly. Click him to bring the bubble back.
- **Wags his finger while thinking**, with a progress line built from the page itself ("Calculating the real discount on $298.00, to the cent…").
- **Answers in a plain bubble**: verdict, a 10-block score meter, price and review checks, one "um, actually" note built from a real finding ("Um, actually, '87% off' only means something if anyone ever paid $149.99."), pros and cons, then quick questions and a free-text box.
- **Hover over him** for a shopping fun fact. Poke him too much and he'll tell you.
- **Interactive**: his eyes follow your cursor, you can drag him anywhere (the spot is remembered), Esc closes the bubble, and he's a real button for keyboard users.
- **Optional 8-bit sounds**, generated with Web Audio (no audio files), off by default.
- **Easy to silence**: the ⋯ menu hides him on a site, and the popup's Gateway tab turns him off everywhere.

The UI lives in a shadow root, so the shop's CSS can't restyle it, and model output is always inserted as text, never HTML. Gateway calls go through the extension's service worker. The mascot is original pixel art defined as character grids in `scripts/build_sprite.py`; edit the grids and run `python3 scripts/build_sprite.py` to regenerate `extension/buddy-sprite.js`.

## Free to run

ShopSplain is built to cost nothing with free API keys (Gemini via [Google AI Studio](https://aistudio.google.com/apikey), Groq via [console.groq.com](https://console.groq.com/keys)):

- **Answer cache.** A verdict, or a first question about a product, is answered by an AI once and then served from Redis for a day (`CACHE_TTL_SECONDS`). The same product reached through a different URL counts as the same product.
- **Daily caps.** Each provider gets a per-day budget (`DAILY_REQUEST_LIMITS`, default OpenAI 50, Anthropic 50, Gemini 200, Groq 900). When it's used up, that provider is skipped until tomorrow (UTC) without counting as a failure, and requests move on to the next one.
- **Paid engines fail closed.** OpenAI and Anthropic (`PAID_PROVIDERS`) are only called when they have a cap and the shared counter in Redis is reachable. If Redis is down, or a paid engine has no cap, it's skipped rather than called uncounted.
- **Size limits.** Product text, reviews and chat messages are cut to a fixed length (`MAX_TEXT_CHARS`, `MAX_DESCRIPTION_CHARS`, `MAX_LIST_ITEMS`, `MAX_CHAT_MESSAGES`), so no single request can make a large AI call.
- **Offline rules engine.** The last stop in every chain needs no key at all, so a verdict always comes back.

The dashboard shows each provider's free calls used today, and every answer says whether it came from an AI, the cache or the rules engine.

## Put it online for free

Running on your own machine is fine for development. To have the extension work anywhere, with nothing running locally, host the gateway on free plans:

| Piece | Free option | Notes |
| :--- | :--- | :--- |
| Gateway | [Render](https://render.com) web service (`render.yaml`) | Redeploys on every push to `main`. Sleeps after 15 idle minutes; the `keep-awake` workflow pings it every 10. |
| Redis | [Upstash](https://upstash.com) free database | 500K commands a month. Supports the Lua scripts and streams the breaker uses. |
| AI | Gemini and Groq free keys | Daily caps and the answer cache keep usage inside the free tiers. |
| Extension | GitHub release zip (`release-extension` workflow) | The Chrome Web Store needs a one-time developer fee; the zip doesn't. |

1. **Redis:** create a free Upstash database and copy its `rediss://…` URL.
2. **Gateway:** in Render, choose New > Blueprint and pick this repository. Paste the Redis URL and your Gemini and Groq keys when asked. OpenAI and Anthropic are left out; add their keys later in the dashboard if you want them (they are capped by `DAILY_REQUEST_LIMITS`). Render generates `ADMIN_TOKEN` (find it under the service's Environment tab) and sets `ENABLE_CHAOS=false`.
3. **Check it:** `BASE=https://<your-service>.onrender.com ./scripts/smoke_test.sh` (the chaos checks are skipped automatically when chaos is off).
4. **Keep it awake:** add a repository variable `GATEWAY_URL` with the same address (Settings > Secrets and variables > Actions > Variables).
5. **Extension:** in its popup's Gateway tab, set the address to your Render URL and allow the permission prompt.

What changes on a public deployment:

- **Nobody can break it.** With `ENABLE_CHAOS=false` the fault-injection endpoints are off, and the landing page's plugs run the same breaker rules as a simulation in the visitor's browser.
- **Operator actions need the token.** Breaker resets and health probes need `X-Admin-Token`; the dashboard asks for it once per tab.
- **Fair use.** Each client gets 30 analyses or questions per 10 minutes (`RATE_LIMIT_REQUESTS`), on top of the daily AI caps.
- **Gentle on free Redis.** The status endpoint is cached for a few seconds, the dashboard polls every 5 seconds on a hosted gateway, and it pauses after 10 idle minutes.

## How the gateway stays up

```mermaid
stateDiagram-v2
    [*] --> CLOSED
    CLOSED --> OPEN: 3 failures in a row
    OPEN --> HALF_OPEN: cooldown (5 s) elapses
    HALF_OPEN --> CLOSED: 2 canary requests succeed
    HALF_OPEN --> OPEN: any canary fails
```

Each task has an ordered chain of engines (`config.py`):

| Task | Chain |
| :--- | :--- |
| `product_analysis` | openai, anthropic, gemini, groq, mock |
| `sentiment_audit` | anthropic, openai, gemini, groq, mock |
| `price_check` | gemini, groq, openai, mock |
| `chat` | openai, gemini, groq, anthropic, mock |

The router uses the first engine whose breaker admits the request. Failures are recorded against that engine and the request moves on, so the caller gets one answer plus a `failover_history` explaining what was skipped.

![Operator dashboard with OpenAI tripped and traffic flowing to Anthropic](docs/screenshots/dashboard.png)

### Design decisions

- **One atomic Lua script per breaker operation.** Read-decide-write happens inside Redis, so any number of gateway replicas agree on state. There's no window where two instances both see "2 failures" and both trip, or where one wipes another's canary count.
- **Redis's clock, not each server's.** Cooldowns are measured with `TIME` inside the script, so replicas with skewed clocks still agree on when an engine may be retried.
- **Canary slots, not a free-for-all.** In `HALF_OPEN` only `CB_HALF_OPEN_MAX_CALLS` requests (default 1) reach a recovering engine at once; the rest fail over. A slot is a lease that expires after `CB_CANARY_LEASE_SECONDS`, so a canary that crashes mid-request can't wedge the breaker in `HALF_OPEN` forever.
- **Degrade, don't stall.** Redis calls use a 0.5 s timeout. If Redis is unreachable each replica falls back to an in-memory breaker with identical rules, and switches back when Redis returns (`storage` in `/api/providers/status` shows which is in use).
- **An event stream for free.** Every transition is appended to a capped Redis stream (`cb:events`) inside the same script, which powers `/api/events`, the dashboard timeline and the landing page's narration.
- **Honest fallbacks.** The last engine in every chain is a deterministic rules engine (`rules_engine.py`) that scores rating confidence, discount sanity and fake-review signals: unverified buyers, incentivised reviews, copy-pasted praise and polarised ratings. It's what makes the project usable offline, and it is always labelled.

## API

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/analyze-product` | Verdict, score, deal check and fake-review risk for a product |
| `POST` | `/api/chat` | Questions about a product |
| `GET` | `/api/providers/status` | Every breaker's state, counters, storage and whether the engine is live or simulated |
| `GET` | `/api/events` | Recent breaker transitions across all replicas |
| `POST` | `/api/circuit-breaker/reset` | Close one breaker (`?provider=`) or all |
| `POST` | `/api/health-probe?provider=` | Send one probe; it counts as a canary result |
| `POST` | `/api/chaos/inject` | Inject `error`, `rate_limit`, `latency`, `timeout` or `force_open` |
| `POST` | `/api/chaos/clear` | Clear one provider's fault (`?provider=`) or all |
| `GET` | `/health`, `/metrics` | Liveness, Prometheus |

Prometheus metric names (`llm_requests_total`, `llm_request_duration_seconds`, `circuit_breaker_state`, `circuit_breaker_transitions_total`, `failover_events_total`, `active_inflight_requests`) are stable; dashboards and scrape configs depend on them.

## Configuration

All settings are environment variables or `.env` entries; see [`.env.example`](.env.example) for the full list. The ones you're most likely to change:

| Variable | Default | Meaning |
| :--- | :--- | :--- |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY` | empty | Live engines. Missing keys are simulated. |
| `SIMULATE_MISSING_PROVIDERS` | auto | Unset: simulate keyless engines only when no key is set at all. `true` / `false` forces simulate / skip. |
| `MODEL_GEMINI`, `MODEL_GROQ` | `gemini/gemini-3.1-flash-lite`, `groq/openai/gpt-oss-20b` | LiteLLM model names. Check your provider's model list if a call fails with "model not found". |
| `CB_FAILURE_THRESHOLD` / `CB_COOLDOWN_SECONDS` / `CB_SUCCESS_THRESHOLD` | 3 / 5.0 / 2 | Breaker rules |
| `CB_HALF_OPEN_MAX_CALLS` | 1 | Concurrent canary requests while recovering |
| `CACHE_TTL_SECONDS` | `86400` | How long verdicts and first questions are served from cache. `0` turns caching off. |
| `DAILY_REQUEST_LIMITS` | `{"openai": 50, "anthropic": 50, "gemini": 200, "groq": 900}` | Live AI calls per provider per UTC day before it's skipped until tomorrow. Paid engines without an entry are never called. |
| `CORS_ORIGINS` | `["*"]` | Browser origins allowed to call the API. On a public deployment, set it to your gateway's URL. |
| `TRUSTED_PROXY_HOPS` / `CLIENT_IP_HEADER` | 1 / empty | How the rate limiter finds the client's address behind a proxy |
| `ADMIN_TOKEN` | empty | When set, operator actions need the `X-Admin-Token` header. With `ENVIRONMENT=production` and no token, operator actions are off. |
| `RATE_LIMIT_REQUESTS` / `RATE_LIMIT_WINDOW_SECONDS` | 30 / 600 | Analyses and questions allowed per client per window (`0` turns it off) |
| `ENABLE_CHAOS` | `true` | Turn off on any public deployment |

## Tests

```bash
pytest -q                                            # 88 tests, no network or API keys needed
docker compose up -d --build && ./scripts/smoke_test.sh   # end-to-end check of the full stack
```

They run against `fakeredis` with Lua support, so the real breaker script is exercised. Coverage includes every state transition in both Redis and in-memory modes, two breaker instances racing on one Redis (exactly one trip, exactly one promotion to `HALF_OPEN`), canary slot limits and lease expiry, races under simulated network latency, Redis outage fallback and recovery, the rules engine's verdicts, failover routing, chaos injection and every API endpoint. See [docs/TESTING.md](docs/TESTING.md) for the Docker smoke test and the manual extension checklist.

## Layout

```
gateway/
  main.py             FastAPI app and routes
  circuit_breaker.py  Lua-scripted Redis breaker + in-memory twin
  router.py           Task chains, failover, health probes
  providers.py        LiteLLM adapter; routes keyless engines to the rules engine
  rules_engine.py     Offline product analysis and chat
  budget.py           Answer cache and per-provider daily caps
  persona.py          Splain's voice: chat prompt and offline phrasing
  shopping_service.py Prompts, JSON parsing, response shaping
  chaos.py            Fault injection
  metrics.py          Prometheus metrics
  static/             Landing page, dashboard, demo store, shared CSS/JS, fonts
extension/            Chrome extension (Manifest V3) with the pixel assistant
scripts/              Sprite generator, Docker smoke test
tests/                pytest suite
```

## Known limits

- Chaos faults are held in each gateway process's memory, not in Redis. With several replicas, inject a fault on each one, or put them behind a single instance for demos. Breaker state *is* shared.
- The rules engine can judge discounts only against the list price on the page; it has no price history, and it can't suggest alternatives offline.
- The Redis client is synchronous. Short timeouts keep the event loop responsive, but a move to `redis.asyncio` would remove the blocking entirely.

## Licence

MIT, see [LICENSE](LICENSE). Fonts: Big Shoulders Display, Hanken Grotesk and Pixelify Sans, all under the SIL Open Font License (`gateway/static/fonts/OFL-LICENSE.txt`, `extension/fonts/`).
