# RegimeX - Cross-Market AI Market Regime Terminal

RegimeX is a cross-market market-regime intelligence platform for Indian and US markets. It combines FastAPI, WebSockets, SQLite, technical indicators, a 4-regime Random Forest classifier, exact TreeSHAP explanations, chronological backtesting, and a responsive terminal-style web dashboard.

The latest interface is organized as a single dark trading workspace with sidebar navigation, market and interval controls, live connection status, interactive charts, persisted regime history, model analytics, and system settings.

> **Disclaimer:** RegimeX is for quantitative research and market-regime analysis, not investment advice. Provider availability and market data freshness are shown explicitly in the UI as `LIVE`, `DELAYED`, `STALE`, or `UNAVAILABLE`.

---

## Dashboard

### Workspace navigation

- **Overview** - current regime, class probabilities, ATR compression, volatility state, latest bar, interactive price chart, top regime drivers, and recent switches.
- **Market Analysis** - RSI, ADX, VWAP, EMA, Bollinger Bands, ATR, volatility diagnostics, session statistics, and recent validated OHLCV candles.
- **AI Intelligence** - Random Forest and local TreeSHAP explanations, top feature drivers, model status, on-demand training, and the complete causal feature vector.
- **Regime History** - SQLite-persisted regime transitions and the latest persisted bar classifications.
- **Model Analytics** - chronological holdout metrics, classification results, confusion matrix, backtesting, and strategy vs Buy & Hold equity curves.
- **Settings** - default chart type, automatic refresh interval, provider and WebSocket status, and recent provider audit logs.

### Market controls

- Filter by **India / NSE** or **United States / NYSE-NASDAQ**.
- Select from 14 supported symbols:
  - India: NIFTY 50, BANK NIFTY, RELIANCE, HDFC BANK, TCS, INFY, and ICICI BANK.
  - US: S&P 500, NASDAQ 100, SPY, QQQ, AAPL, MSFT, and NVDA.
- Switch between `1m`, `5m`, `15m`, `30m`, `1h`, and `1d` bars.
- The `5s` interval is displayed in the UI but remains disabled until a tick-level stream is available.

### Interactive charts

The overview chart supports:

- Candlestick
- Heikin-Ashi
- OHLC bars
- Line / Area
- EMA 9/21
- Bollinger Bands
- VWAP
- Bullish, bearish, sideways, and high-volatility regime markers
- Drag-to-pan
- Scroll-to-zoom
- Reset view
- Hover tooltips with OHLCV and indicator values

The interface is responsive: on smaller screens, the sidebar becomes a collapsible mobile navigation panel.

---

## Core Capabilities

- **Cross-market market data**
  - India: Upstox v3 REST/WebSocket with Yahoo Finance fallback.
  - US: Alpaca Market Data API v2 REST/WebSocket with Yahoo Finance fallback.
  - Provider, latency, market-open state, cached/stale state, and fetch status are surfaced throughout the dashboard.
- **Data validation**
  - OHLC envelope checks, malformed-bar filtering, NaN removal, SQLite provider logs, and honest `LIVE` / `DELAYED` / `STALE` / `UNAVAILABLE` status labels.
- **Technical analysis**
  - RSI, ATR, VWAP, EMA, ADX and directional indicators, Bollinger Bands, volatility ratios, ATR compression, opening-range width, variance ratio, and price efficiency.
- **Four-regime classification**
  - Bullish, Bearish, Sideways, and High Volatility with probability distributions.
  - Chronological holdout evaluation using purge gaps and `TimeSeriesSplit`.
  - Exact path-dependent TreeSHAP local explanations and feature importance.
  - A causal heuristic fallback when no compatible trained model is loaded.
- **SQLite persistence**
  - Stores market candles, indicators, model predictions, regime transitions, model versions, and provider logs in `regimex.db`.
- **Chronological backtesting**
  - Compares a regime-aware strategy against Buy & Hold.
  - Reports return, Sharpe ratio, maximum drawdown, win rate, turnover, transaction-cost impact, and per-regime returns.
- **Live updates**
  - REST snapshots and a `/ws/dashboard` WebSocket stream with automatic reconnect behavior and symbol/interval subscription updates.

---

## Setup

### 1. Create a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2. Configure provider credentials

Copy the example environment file:

```powershell
Copy-Item .env.example .env
```

Configure the variables you need:

```dotenv
# Indian NSE live data
UPSTOX_ACCESS_TOKEN=
UPSTOX_API_KEY=
UPSTOX_API_SECRET=

# US market live data
ALPACA_API_KEY=
ALPACA_SECRET_KEY=
ALPACA_DATA_FEED=iex

# Optional fallback and runtime settings
REGIMEX_ENABLE_YFINANCE=true
REGIMEX_DB_URL=sqlite:///regimex.db
REGIMEX_CACHE_SECONDS=20
REGIMEX_LIVE_POLL_SECONDS=15
```

Credentials are read by the Python backend and are not exposed by the browser.

Yahoo Finance fallback is enabled by default. With no live provider credentials, the application can still use supported Yahoo Finance symbols and persist data locally.

### 3. Start the application

```powershell
python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

### 4. Train a model

From the command line:

```powershell
python train.py --symbol "NIFTY 50" --interval 5m
python train.py --symbol SPY --interval 5m
python train.py --symbol "NIFTY 50" --interval 5m --from-db
```

You can also select a symbol and interval in the dashboard, open **AI Intelligence**, and select **Train 4-Regime Model**.

The active model is stored in `regimex_model.joblib` and registered in SQLite. Set `REGIMEX_MODEL_PATH` to use a different model file.

---

## API Reference

- `GET /` - Terminal dashboard
- `GET /api/health` - Service health
- `GET /api/status` - Provider capabilities, stream status, model state, and recent provider logs
- `GET /api/symbols` - Supported symbols, markets, intervals, chart types, and regimes
- `GET /api/dashboard?symbol=NIFTY%2050&interval=5m&force_refresh=false` - Complete dashboard snapshot
- `GET /api/market-data?symbol=SPY&interval=15m` - Validated OHLCV bars
- `GET /api/candles?symbol=NIFTY%2050&interval=5m&limit=360&refresh=false` - Persisted or fetched candles
- `GET /api/regime/current?symbol=NIFTY%2050&interval=5m` - Current regime, probabilities, indicators, and volatility
- `GET /api/regime/history?symbol=NIFTY%2050&interval=5m&limit=100` - Persisted classifications
- `GET /api/regime/transitions?symbol=NIFTY%2050&interval=5m&limit=30` - Persisted transitions
- `GET /api/model/insights?symbol=NIFTY%2050&interval=5m` - Feature importance, local SHAP, and causal feature values
- `GET /api/model/performance` - Active model version and evaluation metrics
- `POST /api/model/train?symbol=NIFTY%2050&interval=5m&from_db=false` - Train and register a 4-regime model
- `GET /api/backtest?symbol=NIFTY%2050&interval=5m&cost_bps=2.0&long_only=false` - Chronological strategy backtest
- `WS /ws/dashboard?symbol=NIFTY%2050&interval=5m` - Live snapshot and subscription updates

---

## Data Statuses

| Status | Meaning |
|---|---|
| `LIVE` | Data was fetched successfully from a live provider |
| `DELAYED` | Data is available but subject to provider delay or fallback behavior |
| `STALE` | The latest usable SQLite cache is serving when a live refresh is unavailable |
| `UNAVAILABLE` | No usable provider or cache result is available |

---

## Tests

The test suite uses deterministic mock OHLCV data and isolated temporary SQLite databases, so API credentials and network access are not required:

```powershell
python -m pytest -v
```

---

## Project Layout

```text
app.py              FastAPI REST and WebSocket backend
backtest.py         Causal regime strategy backtesting
config.py           Markets, symbols, intervals, chart types, and environment config
database.py         SQLAlchemy models and SQLite persistence helpers
features.py         OHLCV validation and causal technical feature engineering
live_stream.py      WebSocket connections and live provider stream orchestration
ml_engine.py        Random Forest, heuristic fallback, and TreeSHAP explanations
providers.py        Upstox, Alpaca, Yahoo Finance, caching, and status handling
train.py            Chronological model training CLI
static/
  index.html        Tabbed terminal dashboard
  styles.css        Responsive dark terminal theme
  app.js            Chart engine, WebSocket client, UI state, SHAP, and backtest views
tests/              Provider, feature, ML, database, backtest, and API tests
```
