# RegimeX

RegimeX is an intraday market-regime dashboard for five-, fifteen-, and thirty-minute OHLCV bars. It serves a custom dark web interface and a small FastAPI backend. Market data and model inference stay in Python; the browser renders the dashboard and chart.

> **Note:** This project is for research and demonstration, not investment advice. Market data from Yahoo Finance may be delayed or unavailable. The classifier's training labels are heuristic proxies, not verified trading signals.

## Features

- Five-, fifteen-, and thirty-minute candlestick and volume chart with pan, zoom, hover details, and regime-transition markers.
- Regime probabilities, ATR compression, volatility score, feature importance, and recent transitions when the required data is available.
- Symbol selection for NIFTY 50, BANK NIFTY, RELIANCE, HDFC BANK, and TCS.
- Configurable automatic refresh, feed/model status, and explicit loading, stale-data, and error states.
- Optional Random Forest model. If the trained model file is absent, the app uses a clearly identified heuristic fallback.

## Requirements

- Python 3.10 or later.
- Network access to install dependencies and retrieve market data from Yahoo Finance.

## Setup and run

From the project directory, create and activate a virtual environment, install dependencies, and start the server:

```powershell
cd C:\Users\q-fun\OneDrive\Desktop\aiml
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m uvicorn app:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Leave the terminal running while you use the dashboard. Stop the server with `Ctrl+C`.

If PowerShell prevents virtual-environment activation, run the server with the environment's executable directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --reload
```

## Train the optional model

Training downloads recent five-minute data, creates heuristic proxy labels, evaluates a chronological holdout, then fits and saves a Random Forest pipeline as `regimex_model.joblib`. The trained model is used with five-minute bars; other intervals use the heuristic classifier instead.

```powershell
python train.py
```

To select another supported Yahoo Finance ticker:

```powershell
python train.py --symbol RELIANCE.NS
```

Restart the server after training so it loads the newly saved model. The saved model is local and is not included in the repository.

## Data and API

The backend fetches up to 60 days of bars from Yahoo Finance and returns the most recent 360 bars. Select 5-, 15-, or 30-minute bars in the dashboard. Successful dashboard responses are cached briefly; use `force_refresh=true` to bypass that cache.

- `GET /` — serves the dashboard.
- `GET /api/health` — returns `{"status":"online"}` when the API is available.
- `GET /api/dashboard?symbol=NIFTY%2050&interval=5m` — returns bars, available features, model status, classification, and regime history. `interval` accepts `5m`, `15m`, or `30m`.
- `GET /api/dashboard?symbol=NIFTY%2050&interval=15m&force_refresh=true` — fetches a fresh fifteen-minute snapshot.

Supported API symbols are `NIFTY 50`, `BANK NIFTY`, `RELIANCE`, `HDFC BANK`, `TCS`, `S&P 500`, and `NASDAQ 100`. The dashboard selector presents the first five.

VWAP dispersion requires usable volume. Training skips features that contain no usable values in the downloaded data, and the saved model records the feature subset it uses. Inference uses that same subset; the heuristic fallback requires only its own inputs. If required feature values are unavailable, classification remains unavailable rather than fabricating volume or VWAP data.

The five-second option is shown as unavailable because Yahoo Finance does not supply five-second bars. The API rejects `interval=5s` rather than resampling slower candles and presenting them as five-second market data. A provider with a genuine five-second feed would be needed to enable it.

## Project layout

```text
app.py             FastAPI routes, market-data retrieval, inference, and API responses
config.py          Symbols, regime names, feature names, and data/model settings
features.py        OHLCV normalization and feature engineering
train.py           Optional Random Forest training and evaluation
requirements.txt   Python runtime dependencies
static/
  index.html       Dashboard structure
  styles.css       Dark responsive dashboard styling
  app.js           Dashboard interactions and chart rendering
```

## Configuration

Edit `config.py` to adjust supported tickers, intervals, bar limits, model path, and feature definitions.
# RegimeX-Intraday-Market-Regime-Classifier
