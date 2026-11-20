# ShopSplain

A Chrome extension that reads the product page you're on and tells you whether
the deal is any good, backed by a small LLM gateway that keeps answering when a
provider goes down.

The gateway (FastAPI) routes each request through a chain of providers
(OpenAI, Anthropic, Gemini, Groq) using LiteLLM. A circuit breaker per provider,
stored in Redis, stops sending traffic to one that keeps failing and lets a few
probe requests through once it has cooled down. If no provider is available, a
local mock answers instead. There's also a chaos endpoint for injecting faults
and a `/metrics` endpoint for Prometheus.

## Running it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q
uvicorn gateway.main:app --port 8000
```

Or with Docker (gateway, Redis and Prometheus):

```bash
docker compose up -d --build
```

API keys go in `.env` (see `.env.example`). Without any keys the mock provider
answers everything.

## Extension

Open `chrome://extensions`, turn on Developer mode, choose Load unpacked and
pick the `extension/` folder. Then open a product page, or the demo page served
by the gateway.

Work in progress.
