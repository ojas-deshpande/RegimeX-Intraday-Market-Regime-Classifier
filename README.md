# RegimeX — Cross-Market AI Market Regime Intelligence Platform

RegimeX is an AI-powered Market Regime Intelligence Platform supporting both **Indian (NSE)** and **US (NYSE / NASDAQ)** financial markets across multiple timeframes (`1m`, `5m`, `15m`, `30m`, `1h`, `1d`). It pairs a FastAPI + WebSocket backend, SQLAlchemy/SQLite persistence, a 4-regime Random Forest classifier with exact TreeSHAP explainability, chronological backtesting, and a dark interactive multi-chart dashboard.

> **Disclaimer:** RegimeX is for quantitative research and market regime analysis, not investment advice. Market data availability and freshness depend on your configured provider credentials (`LIVE`, `DELAYED`, `STALE`, or `UNAVAILABLE` are always labeled explicitly).

---

## Key Capabilities

- **Cross-Market Data Integration (`providers.py`)**
  - **India (NSE):** `NIFTY 50`, `BANK NIFTY`, `RELIANCE`, `HDFC BANK`, `TCS`, `INFY`, `ICICI BANK` via **Upstox v3 REST/WebSocket** (primary when `UPSTOX_ACCESS_TOKEN` is set) with **Yahoo Finance** optional fallback.
  - **United States (NYSE / NASDAQ):** `S&P 500`, `NASDAQ 100`, `SPY`, `QQQ`, `AAPL`, `MSFT`, `NVDA` via **Alpaca Market Data API v2 REST/WebSocket** (primary when `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` are set) with **Yahoo Finance** optional fallback.
  - **Data Validation & Honest Status:** Validates OHLC envelopes, removes malformed/NaN bars, logs every fetch in SQLite, and distinguishes `LIVE`, `DELAYED`, `STALE` (SQLite persisted cache), and `UNAVAILABLE`.
- **Multiple Timeframes & 4 Trading Chart Types (`static/app.js`)**
  - Intervals: `1m`, `5m`, `15m`, `30m`, `1h`, `1d`.
  - Chart types: **Candlestick**, **Heikin-Ashi**, **OHLC Bars**, and **Line / Area**, plus toggleable **EMA 9/21**, **Bollinger Bands**, and **VWAP** overlays and regime-transition markers.
- **Technical Indicators & Volatility Intelligence (`features.py`)**
  - Strictly causal (zero future leakage) **RSI (14)**, **ATR (14/60)**, **VWAP**, **EMA (9/21/50)**, **ADX (14, +DI/-DI)**, **Bollinger Bands (20, 2.0)**, ATR compression, realized-volatility ratio, variance ratio, opening-range width, and price efficiency.
- **4-Regime Machine Learning + TreeSHAP (`ml_engine.py`, `train.py`)**
  - Classifies bars into **Bullish**, **Bearish**, **Sideways**, and **High Volatility** with probability distributions, chronological holdout evaluation (with purge gap + `TimeSeriesSplit`), global feature importance, and exact path-dependent **TreeSHAP** local explanations.
  - Uses a transparent 4-regime causal heuristic fallback when no compatible trained model is present.
- **SQLite Persistence (`database.py`)**
  - Stores `market_candles`, `calculated_indicators`, `model_predictions`, `regime_transitions`, `model_versions`, and `data_provider_logs` in SQLite (`regimex.db`) so history survives server restarts.
- **Chronological Backtesting (`backtest.py`)**
  - Causal regime strategy simulation vs Buy & Hold with transaction costs, Sharpe ratio, max drawdown, win rate, and per-regime return attribution.

---

## Setup & Installation

### 1. Create environment and install dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2. Configure API credentials (optional, recommended for live feeds)

Copy `.env.example` to `.env` and populate your provider keys. Credentials stay strictly server-side in environment variables and are never exposed to frontend code.

```powershell
Copy-Item .env.example .env
```

Environment variables:
- `UPSTOX_ACCESS_TOKEN` (and optional `UPSTOX_API_KEY`, `UPSTOX_API_SECRET`) — enables live Indian NSE historical & WebSocket feeds.
- `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `ALPACA_DATA_FEED=iex` — enables live US market historical & WebSocket feeds.
- `REGIMEX_ENABLE_YFINANCE=true` — optional delayed fallback via Yahoo Finance.
- `REGIMEX_DB_URL=sqlite:///regimex.db` — SQLAlchemy database URL.

If no provider credentials are configured, RegimeX automatically falls back to Yahoo Finance (when online) and persists fetched candles/history in SQLite.

### 3. Run the server

```powershell
python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

### 4. Train the 4-regime Random Forest model

```powershell
python train.py --symbol "NIFTY 50" --interval 5m
# Or for US markets:
python train.py --symbol SPY --interval 5m
# Or train directly from candles already persisted in SQLite:
python train.py --symbol "NIFTY 50" --interval 5m --from-db
```

You can also trigger training directly from the dashboard UI (`Train model` button) or `POST /api/model/train`.

---

## API & WebSocket Reference

- `GET /` — Interactive dark dashboard UI
- `GET /api/health` — Service health check
- `GET /api/status` — System, provider capabilities, WebSocket stream status, and recent provider logs
- `GET /api/symbols` — Supported Indian & US symbols, intervals, chart types, and regimes
- `GET /api/dashboard?symbol=NIFTY%2050&interval=5m&force_refresh=false` — Full dashboard snapshot
- `GET /api/market-data?symbol=SPY&interval=15m` — Validated OHLCV bars and provider status
- `GET /api/candles?symbol=NIFTY%2050&interval=5m` — Persisted historical candles
- `GET /api/regime/current?symbol=NIFTY%2050&interval=5m` — Latest regime, probabilities, indicators, volatility
- `GET /api/regime/history?symbol=NIFTY%2050&limit=100` — Persistent prediction history from SQLite
- `GET /api/regime/transitions?symbol=NIFTY%2050&limit=30` — Persistent regime transitions from SQLite
- `GET /api/model/insights?symbol=NIFTY%2050&interval=5m` — Feature importance and local TreeSHAP contributions
- `GET /api/model/performance` — Active model version metrics, classification report, and confusion matrix
- `POST /api/model/train?symbol=NIFTY%2050&interval=5m` — Train & evaluate 4-regime model chronologically
- `GET /api/backtest?symbol=NIFTY%2050&interval=5m&cost_bps=2.0` — Chronological backtest & regime attribution
- `WS /ws/dashboard?symbol=NIFTY%2050&interval=5m` — Live dashboard updates & upstream tick stream

---

## Running Automated Tests

All tests use deterministic mock OHLCV data and isolated temporary SQLite databases—no API credentials or network access are required:

```powershell
python -m pytest -v
```

---

## Project Layout

```text
app.py              FastAPI REST + WebSocket backend and snapshot orchestration
config.py           Cross-market symbol specs, intervals, chart types, env config
database.py         SQLAlchemy ORM models & SQLite persistence helpers
providers.py        Upstox, Alpaca, and Yahoo Finance market data service
features.py         OHLCV validation, technical indicators, causal features, Heikin-Ashi
ml_engine.py        4-regime Random Forest, chronological evaluation, exact TreeSHAP
backtest.py         Chronological walk-forward backtester & regime attribution
live_stream.py      WebSocket ConnectionManager & Upstox/Alpaca WS listeners
train.py            CLI training & SQLite model version registration
static/
  index.html        Dark multi-market terminal layout
  styles.css        Responsive dark theme styling
  app.js            Multi-chart canvas engine, WS client, SHAP & backtest UI
tests/              Pytest suite covering providers, features, ML/SHAP, DB, backtest, API
```
