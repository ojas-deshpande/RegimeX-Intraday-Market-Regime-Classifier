"""End-to-end tests for FastAPI REST endpoints and WebSocket live stream."""
from __future__ import annotations

from fastapi.testclient import TestClient

import app as regimex_app
from providers import MarketDataService
from tests.conftest import make_synthetic_ohlcv


class _MockMarketProvider:
    def __init__(self, name: str, bars_by_market: dict):
        self.name = name
        self._bars = bars_by_market

    def is_configured(self) -> bool:
        return True

    def fetch(self, spec, interval: str, limit: int = 360):
        df = self._bars[spec.market].copy()
        df.columns = [c.lower() for c in df.columns]
        return df.tail(limit)


def test_rest_and_websocket_apis_with_mock_data(isolated_db, tmp_path, monkeypatch):
    # Isolate model path so tests don't mutate repo regimex_model.joblib
    monkeypatch.setattr("ml_engine.MODEL_PATH", str(tmp_path / "test_model.joblib"))
    monkeypatch.setattr("app.MODEL_PATH", str(tmp_path / "test_model.joblib"), raising=False)

    bars_map = {
        "IN": make_synthetic_ohlcv(360, start="2026-10-01 09:15:00+05:30", seed=11),
        "US": make_synthetic_ohlcv(360, start="2026-10-01 09:30:00-04:00", seed=22),
    }
    mock_svc = MarketDataService(
        upstox=_MockMarketProvider("upstox", bars_map),
        alpaca=_MockMarketProvider("alpaca", bars_map),
        yfinance_provider=_MockMarketProvider("yfinance", bars_map),
    )
    monkeypatch.setattr(regimex_app, "market_service", mock_svc)

    with TestClient(regimex_app.app) as client:
        assert client.get("/api/health").json()["status"] == "online"
        assert client.get("/").status_code == 200

        syms = client.get("/api/symbols").json()
        assert len(syms["symbols"]) >= 10
        assert len(syms["chart_types"]) >= 3
        assert len(syms["intervals"]) >= 6

        # Indian dashboard
        dash_in = client.get("/api/dashboard?symbol=NIFTY%2050&interval=5m")
        assert dash_in.status_code == 200
        d_in = dash_in.json()
        assert d_in["provider"]["name"] == "upstox"
        assert d_in["regime"]["name"] in {"Bullish", "Bearish", "Sideways", "High Volatility"}
        assert len(d_in["regime"]["probabilities"]) == 4
        assert "rsi" in d_in["indicators"]
        assert "ha_close" in d_in["bars"][0]

        # US dashboard + 1h interval
        dash_us = client.get("/api/dashboard?symbol=AAPL&interval=1h")
        assert dash_us.status_code == 200
        d_us = dash_us.json()
        assert d_us["market"] == "US"
        assert d_us["currency"] == "USD"
        assert d_us["provider"]["name"] == "alpaca"

        # Train model via API and verify SHAP + performance appear
        train_resp = client.post("/api/model/train?symbol=NIFTY%2050&interval=5m")
        assert train_resp.status_code == 200
        regimex_app.clear_dashboard_cache()

        insights = client.get("/api/model/insights?symbol=NIFTY%2050&interval=5m").json()
        assert insights["model"]["available"] is True
        assert insights["shap"] is not None
        assert len(insights["feature_importance"]) >= 5

        perf = client.get("/api/model/performance").json()
        assert perf["trained_model_loaded"] is True
        assert perf["active_version"] is not None

        # Persisted candles, history, transitions, backtest, status
        assert client.get("/api/candles?symbol=NIFTY%2050&interval=5m").status_code == 200
        assert client.get("/api/regime/current?symbol=NIFTY%2050&interval=5m").status_code == 200
        assert client.get("/api/regime/history?symbol=NIFTY%2050").json()["count"] > 0
        assert client.get("/api/regime/transitions?symbol=NIFTY%2050").json()["count"] >= 1
        assert client.get("/api/backtest?symbol=NIFTY%2050&interval=5m").json()["bars_analyzed"] > 50
        assert client.get("/api/status").json()["status"] == "online"

        # Validation errors
        assert client.get("/api/dashboard?symbol=UNKNOWN").status_code == 400
        assert client.get("/api/dashboard?symbol=NIFTY%2050&interval=5s").status_code == 400

        # WebSocket live updates
        with client.websocket_connect("/ws/dashboard?symbol=NIFTY%2050&interval=5m") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "dashboard_update"
            assert msg["data"]["symbol"] == "NIFTY 50"
            ws.send_json({"action": "subscribe", "symbol": "AAPL", "interval": "15m"})
            msg2 = ws.receive_json()
            assert msg2["type"] == "dashboard_update"
            assert msg2["data"]["symbol"] == "AAPL"
            assert msg2["data"]["interval"] == "15m"
