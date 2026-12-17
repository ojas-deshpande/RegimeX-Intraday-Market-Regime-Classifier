"""RegimeX FastAPI backend, market intelligence APIs, and live WebSocket server."""
from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backtest import run_backtest
from config import (
    APP_NAME,
    APP_VERSION,
    BAR_LIMIT,
    BASE_DIR,
    CACHE_SECONDS,
    CHART_TYPES,
    DEFAULT_SYMBOL_KEY,
    FEATURES,
    INTERVAL,
    REGIME_COLORS,
    REGIME_NAMES,
    SUPPORTED_INTERVALS,
    SYMBOL_SPECS,
)
from database import (
    get_active_model_version,
    get_recent_provider_logs,
    get_regime_history,
    get_regime_transitions,
    get_session,
    init_db,
    load_candles,
    record_model_version,
    sync_regime_transitions,
    upsert_indicators,
    upsert_predictions,
)
from features import compute_heikin_ashi, engineer_features
from live_stream import LiveStreamManager
from ml_engine import (
    classify_regimes,
    get_feature_importance,
    load_model_bundle,
    train_and_evaluate,
)
from providers import MarketDataService, MarketDataUnavailableError

STATIC_DIR = BASE_DIR / "static"
logger = logging.getLogger("regimex.app")

_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()
market_service = MarketDataService()


def finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, 6) if np.isfinite(number) else None


def clear_dashboard_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _validate_symbol_interval(symbol: str, interval: str) -> None:
    if symbol not in SYMBOL_SPECS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported symbol '{symbol}'. Choose one of: {', '.join(SYMBOL_SPECS)}.",
        )
    if interval not in SUPPORTED_INTERVALS:
        if interval == "5s":
            detail = "Five-second bars require a tick-level stream and are currently unavailable."
        else:
            detail = f"Unsupported interval '{interval}'. Choose one of: {', '.join(SUPPORTED_INTERVALS)}."
        raise HTTPException(status_code=400, detail=detail)


def _volatility_state(vol_score: float | None, atr_comp: float | None, bb_width: float | None) -> str:
    if vol_score is None:
        return "Unavailable"
    if vol_score >= 1.55 or (atr_comp is not None and atr_comp >= 1.35) or (bb_width is not None and bb_width >= 0.055):
        return "High / Expanding"
    if vol_score >= 1.10:
        return "Elevated"
    if vol_score <= 0.72:
        return "Compressed / Low"
    return "Normal"


def build_dashboard_snapshot(symbol: str, interval: str = INTERVAL, force_refresh: bool = False) -> dict[str, Any]:
    _validate_symbol_interval(symbol, interval)
    now = time.monotonic()
    cache_key = (symbol, interval)
    if not force_refresh:
        with _cache_lock:
            cached = _cache.get(cache_key)
            if cached and (now - cached[0]) < CACHE_SECONDS:
                return cached[1]

    spec = SYMBOL_SPECS[symbol]
    result = market_service.fetch_ohlcv(symbol, interval=interval, limit=BAR_LIMIT)
    bars_df = result.df
    frame = engineer_features(bars_df, interval=interval, market_tz=spec.timezone)
    ha_df = compute_heikin_ashi(bars_df)

    trained_model, model_meta, model_note = load_model_bundle()
    probabilities, is_fallback, shap_info = classify_regimes(frame, model=trained_model)
    valid_probs = probabilities.dropna()

    latest_probs = valid_probs.iloc[-1] if not valid_probs.empty else None
    regime_id = int(latest_probs.idxmax()) if latest_probs is not None else None
    current = frame.iloc[-1]
    prev_close = float(frame["close"].iloc[-2]) if len(frame) >= 2 else float(current["close"])
    last_close = float(current["close"])
    change = last_close - prev_close
    change_pct = (change / prev_close * 100.0) if prev_close else 0.0

    # Persist indicators, predictions & transitions in SQLite
    with get_session() as session:
        active_ver = get_active_model_version(session)
        ver_id = active_ver["id"] if (active_ver and not is_fallback) else None
        upsert_indicators(session, symbol, interval, frame)
        upsert_predictions(
            session,
            symbol,
            interval,
            probabilities,
            model_version_id=ver_id,
            shap_latest=shap_info,
            is_fallback=is_fallback,
        )
        transitions = sync_regime_transitions(session, symbol, interval, probabilities, frame["close"])
        recent_predictions = get_regime_history(session, symbol, interval, limit=40)

    bars: list[dict[str, Any]] = []
    for stamp, candle in frame.iterrows():
        ha_row = ha_df.loc[stamp]
        bars.append({
            "time": pd.Timestamp(stamp).isoformat(),
            "open": finite_number(candle["open"]),
            "high": finite_number(candle["high"]),
            "low": finite_number(candle["low"]),
            "close": finite_number(candle["close"]),
            "volume": finite_number(candle["volume"]) or 0.0,
            "ha_open": finite_number(ha_row["open"]),
            "ha_high": finite_number(ha_row["high"]),
            "ha_low": finite_number(ha_row["low"]),
            "ha_close": finite_number(ha_row["close"]),
            "ema_9": finite_number(candle.get("ema_9")),
            "ema_21": finite_number(candle.get("ema_21")),
            "ema_50": finite_number(candle.get("ema_50")),
            "vwap": finite_number(candle.get("vwap")),
            "bb_upper": finite_number(candle.get("bb_upper")),
            "bb_middle": finite_number(candle.get("bb_middle")),
            "bb_lower": finite_number(candle.get("bb_lower")),
            "rsi": finite_number(candle.get("rsi")),
            "adx": finite_number(candle.get("adx")),
        })

    importance = get_feature_importance(trained_model) if not is_fallback else None
    if not is_fallback and trained_model is not None:
        model_status = {
            "available": True,
            "trained_model_available": True,
            "name": "Random Forest (4-Regime)",
            "detail": f"Trained ML + TreeSHAP · {SUPPORTED_INTERVALS[interval]}",
            "version_tag": (model_meta or {}).get("version_tag") or (active_ver["version_tag"] if active_ver else "local-joblib"),
        }
    else:
        model_status = {
            "available": False,
            "trained_model_available": False,
            "name": "Heuristic fallback (4-Regime)",
            "detail": model_note or "No 4-regime trained model loaded; using causal heuristic rules.",
            "version_tag": None,
        }

    vol_score = finite_number(current.get("volatility_score"))
    atr_comp = finite_number(current.get("atr_compression"))
    bb_w = finite_number(current.get("bb_width"))

    performance_summary = None
    if active_ver is not None:
        performance_summary = {
            "version_tag": active_ver["version_tag"],
            "trained_symbol": active_ver["trained_symbol"],
            "interval": active_ver["interval"],
            "accuracy": active_ver["accuracy"],
            "f1_weighted": active_ver["f1_weighted"],
            "metrics": active_ver["metrics"],
            "created_at": active_ver["created_at"],
        }
    elif model_meta and "metrics" in model_meta:
        performance_summary = {
            "version_tag": model_meta.get("version_tag"),
            "trained_symbol": model_meta.get("trained_symbol"),
            "interval": model_meta.get("interval"),
            "accuracy": model_meta["metrics"].get("accuracy"),
            "f1_weighted": model_meta["metrics"].get("f1_weighted"),
            "metrics": model_meta["metrics"],
            "created_at": model_meta.get("trained_at"),
        }

    payload = {
        "symbol": symbol,
        "display_name": spec.display_name,
        "market": spec.market,
        "exchange": spec.exchange,
        "currency": spec.currency,
        "locale": spec.locale,
        "timezone": spec.timezone,
        "ticker": spec.yahoo_ticker,
        "interval": interval,
        "interval_label": SUPPORTED_INTERVALS[interval],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "local_generated_at": datetime.now(ZoneInfo(spec.timezone)).isoformat(),
        "latest_timestamp": pd.Timestamp(frame.index[-1]).isoformat(),
        "bar_count": len(bars),
        "price": {
            "last": finite_number(last_close),
            "prev_close": finite_number(prev_close),
            "change": finite_number(change),
            "change_pct": finite_number(change_pct),
            "high": finite_number(current["high"]),
            "low": finite_number(current["low"]),
            "volume": finite_number(current["volume"]) or 0.0,
        },
        "provider": {
            "name": result.provider,
            "data_status": result.data_status,
            "is_market_open": result.is_market_open,
            "latency_ms": result.latency_ms,
            "message": result.message,
            "chain": result.provider_chain,
        },
        "bars": bars,
        "regime_names": REGIME_NAMES,
        "regime_colors": REGIME_COLORS,
        "regime": (
            {
                "id": regime_id,
                "name": REGIME_NAMES[regime_id],
                "color": REGIME_COLORS[regime_id],
                "confidence": float(latest_probs.max()),
                "probabilities": [float(latest_probs.get(i, 0.0)) for i in range(len(REGIME_NAMES))],
                "is_fallback": is_fallback,
            }
            if latest_probs is not None and regime_id is not None
            else None
        ),
        "classification_error": (
            None if latest_probs is not None else "Insufficient complete bars to compute regime features."
        ),
        "features": {
            "atr_compression": atr_comp,
            "opening_range_width": finite_number(current.get("opening_range_width")),
            "vwap_dispersion": finite_number(current.get("vwap_dispersion")),
            "variance_ratio": finite_number(current.get("variance_ratio")),
            "realized_vol_ratio": finite_number(current.get("realized_vol_ratio")),
            "price_efficiency": finite_number(current.get("price_efficiency")),
            "rsi_norm": finite_number(current.get("rsi_norm")),
            "adx_norm": finite_number(current.get("adx_norm")),
            "ema_trend_slope": finite_number(current.get("ema_trend_slope")),
            "bb_width": bb_w,
            "momentum_roc": finite_number(current.get("momentum_roc")),
            "volatility_score": vol_score,
        },
        "indicators": {
            "rsi": finite_number(current.get("rsi")),
            "atr": finite_number(current.get("atr")),
            "vwap": finite_number(current.get("vwap")),
            "ema_9": finite_number(current.get("ema_9")),
            "ema_21": finite_number(current.get("ema_21")),
            "ema_50": finite_number(current.get("ema_50")),
            "adx": finite_number(current.get("adx")),
            "plus_di": finite_number(current.get("plus_di")),
            "minus_di": finite_number(current.get("minus_di")),
            "bb_upper": finite_number(current.get("bb_upper")),
            "bb_middle": finite_number(current.get("bb_middle")),
            "bb_lower": finite_number(current.get("bb_lower")),
            "bb_width": bb_w,
            "bb_percent_b": finite_number(current.get("bb_percent_b")),
        },
        "volatility": {
            "score": vol_score,
            "state": _volatility_state(vol_score, atr_comp, bb_w),
            "atr_compression": atr_comp,
            "realized_vol_ratio": finite_number(current.get("realized_vol_ratio")),
            "realized_vol_short": finite_number(current.get("realized_vol_short")),
            "realized_vol_long": finite_number(current.get("realized_vol_long")),
            "bb_width": bb_w,
        },
        "history": transitions,
        "recent_predictions": recent_predictions,
        "feature_importance": importance,
        "shap": shap_info,
        "model": model_status,
        "model_performance": performance_summary,
    }

    with _cache_lock:
        _cache[cache_key] = (time.monotonic(), payload)
    return payload


stream_manager = LiveStreamManager(build_dashboard_snapshot)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    await stream_manager.start()
    try:
        yield
    finally:
        await stream_manager.stop()


app = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"status": "online", "app": APP_NAME, "version": APP_VERSION}


@app.get("/api/symbols")
def list_symbols():
    return {
        "symbols": [
            {
                "key": spec.key,
                "display_name": spec.display_name,
                "market": spec.market,
                "exchange": spec.exchange,
                "asset_type": spec.asset_type,
                "currency": spec.currency,
                "timezone": spec.timezone,
                "ticker": spec.yahoo_ticker,
                "has_upstox": bool(spec.upstox_instrument),
                "has_alpaca": bool(spec.alpaca_symbol),
            }
            for spec in SYMBOL_SPECS.values()
        ],
        "intervals": [{"id": k, "label": v} for k, v in SUPPORTED_INTERVALS.items()],
        "chart_types": [{"id": k, "label": v} for k, v in CHART_TYPES.items()],
        "regimes": [
            {"id": i, "name": name, "color": REGIME_COLORS[i]}
            for i, name in enumerate(REGIME_NAMES)
        ],
    }


@app.get("/api/dashboard")
def get_dashboard(
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str = Query(default=INTERVAL),
    force_refresh: bool = Query(default=False),
):
    _validate_symbol_interval(symbol, interval)
    try:
        return build_dashboard_snapshot(symbol, interval, force_refresh=force_refresh)
    except MarketDataUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Dashboard build error for %s (%s)", symbol, interval)
        raise HTTPException(status_code=503, detail=f"Market data unavailable: {exc}") from exc


@app.get("/api/market-data")
def get_market_data(
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str = Query(default=INTERVAL),
    limit: int = Query(default=BAR_LIMIT, ge=10, le=2000),
):
    _validate_symbol_interval(symbol, interval)
    try:
        res = market_service.fetch_ohlcv(symbol, interval=interval, limit=limit)
    except MarketDataUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    bars = [
        {
            "time": pd.Timestamp(ts).isoformat(),
            "open": finite_number(r["open"]),
            "high": finite_number(r["high"]),
            "low": finite_number(r["low"]),
            "close": finite_number(r["close"]),
            "volume": finite_number(r["volume"]) or 0.0,
        }
        for ts, r in res.df.iterrows()
    ]
    return {
        "symbol": symbol,
        "interval": interval,
        "provider": res.provider,
        "data_status": res.data_status,
        "is_market_open": res.is_market_open,
        "latency_ms": res.latency_ms,
        "message": res.message,
        "bar_count": len(bars),
        "bars": bars,
    }


@app.get("/api/candles")
def get_historical_candles(
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str = Query(default=INTERVAL),
    limit: int = Query(default=BAR_LIMIT, ge=10, le=2000),
    refresh: bool = Query(default=False),
):
    _validate_symbol_interval(symbol, interval)
    if refresh:
        try:
            market_service.fetch_ohlcv(symbol, interval=interval, limit=limit)
        except MarketDataUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    with get_session() as session:
        df, provider, data_status = load_candles(session, symbol, interval, limit=limit)

    if df.empty:
        try:
            res = market_service.fetch_ohlcv(symbol, interval=interval, limit=limit)
            df, provider, data_status = res.df, res.provider, res.data_status
        except MarketDataUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "symbol": symbol,
        "interval": interval,
        "provider": provider,
        "data_status": data_status,
        "bar_count": len(df),
        "candles": [
            {
                "time": pd.Timestamp(ts).isoformat(),
                "open": finite_number(r["open"]),
                "high": finite_number(r["high"]),
                "low": finite_number(r["low"]),
                "close": finite_number(r["close"]),
                "volume": finite_number(r["volume"]) or 0.0,
            }
            for ts, r in df.iterrows()
        ],
    }


@app.get("/api/regime/current")
def get_current_regime(
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str = Query(default=INTERVAL),
):
    snap = get_dashboard(symbol=symbol, interval=interval, force_refresh=False)
    return {
        "symbol": snap["symbol"],
        "interval": snap["interval"],
        "latest_timestamp": snap["latest_timestamp"],
        "data_status": snap["provider"]["data_status"],
        "regime": snap["regime"],
        "indicators": snap["indicators"],
        "volatility": snap["volatility"],
    }


@app.get("/api/regime/history")
def api_regime_history(
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    if symbol not in SYMBOL_SPECS:
        raise HTTPException(status_code=400, detail="Unsupported symbol.")
    if interval is not None and interval not in SUPPORTED_INTERVALS:
        raise HTTPException(status_code=400, detail="Unsupported interval.")
    with get_session() as session:
        rows = get_regime_history(session, symbol, interval=interval, limit=limit)
    return {"symbol": symbol, "interval": interval, "count": len(rows), "history": rows}


@app.get("/api/regime/transitions")
def api_regime_transitions(
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
):
    if symbol not in SYMBOL_SPECS:
        raise HTTPException(status_code=400, detail="Unsupported symbol.")
    if interval is not None and interval not in SUPPORTED_INTERVALS:
        raise HTTPException(status_code=400, detail="Unsupported interval.")
    with get_session() as session:
        rows = get_regime_transitions(session, symbol, interval=interval, limit=limit)
    return {"symbol": symbol, "interval": interval, "count": len(rows), "transitions": rows}


@app.get("/api/model/insights")
def api_model_insights(
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str = Query(default=INTERVAL),
):
    snap = get_dashboard(symbol=symbol, interval=interval, force_refresh=False)
    return {
        "symbol": snap["symbol"],
        "interval": snap["interval"],
        "model": snap["model"],
        "regime": snap["regime"],
        "feature_importance": snap["feature_importance"],
        "shap": snap["shap"],
        "features": snap["features"],
    }


@app.get("/api/model/performance")
def api_model_performance():
    trained_model, model_meta, note = load_model_bundle()
    with get_session() as session:
        active = get_active_model_version(session)
    return {
        "trained_model_loaded": trained_model is not None,
        "status_note": note,
        "active_version": active,
        "metadata": model_meta,
        "features": FEATURES,
        "regimes": REGIME_NAMES,
    }


@app.post("/api/model/train")
def api_train_model(
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str = Query(default=INTERVAL),
    from_db: bool = Query(default=False),
):
    _validate_symbol_interval(symbol, interval)
    spec = SYMBOL_SPECS[symbol]
    if from_db:
        with get_session() as session:
            bars, _provider, _status = load_candles(session, symbol, interval, limit=5000)
        if bars.empty:
            raise HTTPException(status_code=404, detail=f"No persisted candles found for {symbol} ({interval}).")
    else:
        try:
            bars = market_service.fetch_ohlcv(symbol, interval=interval, limit=1500).df
        except MarketDataUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    try:
        summary = train_and_evaluate(bars, symbol=symbol, interval=interval, market_tz=spec.timezone)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with get_session() as session:
        record_model_version(
            session=session,
            version_tag=summary["version_tag"],
            model_path=summary["model_path"],
            trained_symbol=symbol,
            interval=interval,
            features=summary["features"],
            metrics=summary["metrics"],
            feature_importance=summary["feature_importance"],
            train_rows=summary["train_rows"],
            test_rows=summary["test_rows"],
        )
    clear_dashboard_cache()
    return {"status": "trained", "summary": summary}


@app.get("/api/backtest")
def api_backtest(
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str = Query(default=INTERVAL),
    cost_bps: float = Query(default=2.0, ge=0.0, le=100.0),
    long_only: bool = Query(default=False),
):
    _validate_symbol_interval(symbol, interval)
    spec = SYMBOL_SPECS[symbol]
    try:
        res = market_service.fetch_ohlcv(symbol, interval=interval, limit=1000)
        report = run_backtest(
            res.df,
            symbol=symbol,
            interval=interval,
            market=spec.market,
            market_tz=spec.timezone,
            cost_bps=cost_bps,
            long_only=long_only,
        )
        report["provider"] = res.provider
        report["data_status"] = res.data_status
        return report
    except MarketDataUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Backtest failed: {exc}") from exc


@app.get("/api/status")
def api_status():
    trained_model, model_meta, note = load_model_bundle()
    with get_session() as session:
        logs = get_recent_provider_logs(session, limit=20)
        active_ver = get_active_model_version(session)
    return {
        "status": "online",
        "app": APP_NAME,
        "version": APP_VERSION,
        "providers": market_service.provider_capabilities(),
        "streams": stream_manager.stream_status(),
        "model": {
            "loaded": trained_model is not None,
            "note": note,
            "active_version": active_ver["version_tag"] if active_ver else (model_meta or {}).get("version_tag"),
        },
        "recent_provider_logs": logs,
    }


@app.websocket("/ws/dashboard")
async def websocket_dashboard(
    websocket: WebSocket,
    symbol: str = Query(default=DEFAULT_SYMBOL_KEY),
    interval: str = Query(default=INTERVAL),
):
    if symbol not in SYMBOL_SPECS:
        symbol = DEFAULT_SYMBOL_KEY
    if interval not in SUPPORTED_INTERVALS:
        interval = INTERVAL

    await stream_manager.connect(websocket, symbol, interval)
    await stream_manager.send_snapshot(websocket, symbol, interval, force_refresh=False)
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            action = msg.get("action")
            req_sym = msg.get("symbol", symbol)
            req_int = msg.get("interval", interval)
            if req_sym in SYMBOL_SPECS and req_int in SUPPORTED_INTERVALS:
                symbol, interval = req_sym, req_int
                if action in {"subscribe", "refresh"}:
                    await stream_manager.update_subscription(websocket, symbol, interval)
                    await stream_manager.send_snapshot(
                        websocket,
                        symbol,
                        interval,
                        force_refresh=(action == "refresh"),
                    )
    except WebSocketDisconnect:
        await stream_manager.disconnect(websocket)
    except Exception:
        await stream_manager.disconnect(websocket)
