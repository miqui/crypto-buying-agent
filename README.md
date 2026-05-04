# crypto-buying-agent

Autonomous crypto price monitoring and buying agent built with the
[OpenAI Agents Python SDK](https://openai.github.io/openai-agents-python/) and the
[Coinbase Exchange REST API](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/introduction).

The agent polls Coinbase on a configurable interval.  When the price of a chosen
coin reaches a target, a GPT-4.1-mini agent reasons about how much to buy
(within configurable min/max limits), performs safety checks, and places a
market buy order — all with full observability via structlog + OpenTelemetry.

## Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) 0.4+
- Coinbase Exchange API credentials (key, secret, passphrase)
- OpenAI API key

## Installation

```bash
uv sync
```

## Configuration

Copy `.env.example` to `.env` and fill in the required values:

```bash
cp .env.example .env
```

| Variable | Required | Default | Description |
|---|---|---|---|
| `OPENAI_API_KEY` | ✅ | — | OpenAI API key |
| `OPENAI_MODEL` | | `gpt-4.1-mini` | LLM model |
| `COINBASE_API_KEY` | ✅ | — | Coinbase Exchange API key |
| `COINBASE_API_SECRET` | ✅ | — | Base64-encoded HMAC secret |
| `COINBASE_API_PASSPHRASE` | ✅ | — | API passphrase |
| `USE_SANDBOX` | | `false` | Use Coinbase sandbox |
| `COIN` | | `BTC-USD` | Trading pair to monitor |
| `TARGET_PRICE_USD` | ✅ | — | Buy trigger price (≤ triggers agent) |
| `POLL_INTERVAL_SECONDS` | | `60` | How often to check the price |
| `MIN_BUY_USD` | | `10.0` | Minimum single order size |
| `MAX_BUY_USD` | | `500.0` | Maximum single order size |
| `MAX_DAILY_SPEND_USD` | | `1000.0` | Rolling 24 h spend cap |
| `MAX_TOTAL_SPEND_USD` | | `5000.0` | Lifetime spend cap |
| `MAX_BUYS_PER_HOUR` | | `3` | Max orders per rolling hour |
| `MAX_PRICE_DRIFT_PCT` | | `1.0` | Abort if price moved > X% since trigger |
| `REQUIRE_APPROVAL` | | `false` | Prompt before each buy |
| `DRY_RUN` | | `false` | Log actions without placing orders |
| `SMTP_HOST` | | — | SMTP server (leave blank to disable email) |
| `SMTP_PORT` | | `587` | SMTP port |
| `SMTP_USER` | | — | SMTP username |
| `SMTP_PASSWORD` | | — | SMTP password |
| `NOTIFY_EMAIL` | | — | Recipient for buy / guardrail alerts |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | | — | OTLP endpoint (blank → stdout) |
| `OTEL_SERVICE_NAME` | | `crypto-buying-agent` | Service name in traces |
| `LOG_LEVEL` | | `INFO` | Log level |
| `JSON_LOGS` | | `true` | Structured JSON logs |
| `STATE_DIR` | | `~/.crypto-buying-agent/` | Spend tracker persistence dir |

## Running locally

```bash
# Start monitoring BTC-USD, buy when price ≤ $60,000
uv run crypto-agent monitor

# Override coin and target at the CLI
uv run crypto-agent monitor --coin ETH-USD --target 3000

# Dry run — see what the agent would do without placing orders
uv run crypto-agent monitor --dry-run

# Require manual confirmation before each buy
uv run crypto-agent monitor --require-approval

# Show current status and spend tracker state
uv run crypto-agent status
```

## Docker

```bash
# Lint
~/.local/bin/hadolint Dockerfile

# Build
docker build -t crypto-buying-agent:latest .
docker buildx build -t crypto-buying-agent:latest .

# Run
docker run --env-file .env crypto-buying-agent:latest

# Dry run
docker run --env-file .env -e DRY_RUN=true crypto-buying-agent:latest
```

## Project structure

```
agent/
  main.py              CLI entry point (typer)
  agent.py             Buying agent definition
  monitor.py           Price polling loop
  context.py           AgentContext dataclass
  core/
    config.py          pydantic-settings (all env vars)
    logging.py         structlog JSON to stdout
    telemetry.py       OpenTelemetry traces + metrics
  coinbase/
    auth.py            HMAC-SHA256 request signing
    client.py          Async Coinbase Exchange client
    models.py          Pydantic API response models
  tools/
    price.py           get_current_price tool
    account.py         get_account_balance tool
    orders.py          place_buy_order tool (all guardrails)
  guardrails/
    buying.py          Input guardrail (pre-flight spend cap check)
  notifications/
    email.py           SMTP email on buy / guardrail trip
  state/
    tracker.py         Spend tracker with disk persistence
tests/
  test_coinbase_auth.py
  test_coinbase_client.py
  test_tracker.py
  test_monitor_trigger.py
```

## Guardrails

Seven independent safety checks prevent runaway spending:

| Check | Where enforced |
|---|---|
| Min / max single buy | `place_buy_order` tool + input guardrail |
| Daily spend cap (rolling 24 h) | `place_buy_order` tool + input guardrail |
| Lifetime spend cap | `place_buy_order` tool + input guardrail |
| Max buys per hour | `place_buy_order` tool + input guardrail |
| USD balance check | `place_buy_order` tool |
| Price drift check | `place_buy_order` tool |
| Human approval | `place_buy_order` tool (when `REQUIRE_APPROVAL=true`) |

The input guardrail fires before the LLM is invoked, blocking the session
immediately if any cap is already exceeded (saving LLM tokens).  The tool-level
checks run again just before order submission for defense-in-depth.

## Observability

- **Logs** — JSON to stdout via structlog; each price check, buy, and guardrail trip is logged
- **Traces** — OTEL spans for `price_poll`, `agent_run`, `get_current_price`, `get_account_balance`, `place_buy_order`
- **Metrics** — `price_check_total`, `buy_executed_total`, `buy_blocked_total`, `buy_amount_usd`
- **Email** — on successful buy or guardrail trip (requires SMTP config)

## Running tests

```bash
uv run pytest -v --tb=short
```

## Deployment notes

- Run as a long-lived container or systemd service.
- Mount a persistent volume at `STATE_DIR` so spend limits survive restarts.
- Use `USE_SANDBOX=true` with the Coinbase sandbox environment for testing.
- Set `OPENAI_AGENTS_DISABLE_TRACING=1` to stop the SDK from sending traces to OpenAI's platform.
- For production, inject secrets via your platform's secret management (AWS Secrets Manager, GCP Secret Manager, etc.) rather than a `.env` file.
