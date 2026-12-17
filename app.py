"""RegimeX HTTP API and static dashboard server."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd
import yfinance as yf
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from config import (
    BAR_LIMIT,
    FEATURES,
    INTERVAL,
    MODEL_PATH,
    PERIOD,
    REGIME_NAMES,
    SUPPORTED_INTERVALS,
    SYMBOLS,
)
from features import engineer_features

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
CACHE_SECONDS = 25
logger = logging.getLogger("regimex")

app = FastAPI(title="RegimeX", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_cache_lock = threading.Lock()
_model_lock = threading.Lock()
_model_loaded = False
_model = None


def load_model():
    global _model, _model_loaded
    with _model_lock:
        if not _model_loaded:
            path = BASE_DIR / MODEL_PATH
            _model = joblib.load(path) if path.exists() else None
            _model_loaded = True
        return _model


def classify(frame: pd.DataFrame, model) -> pd.DataFrame:
    if model is not None:
        model_features = getattr(model, "feature_names_in_", FEATURES)
        model_features = [name for name in model_features if name in frame.columns]
        matrix = frame[model_features].replace([np.inf, -np.inf], np.nan)
        valid = matrix.dropna()
        probabilities = pd.DataFrame(np.nan, index=matrix.index, columns=range(3))
        if not valid.empty:
            predicted = model.predict_proba(valid)
            estimator = model.named_steps.get("randomforestclassifier", model)
            for column, regime in enumerate(estimator.classes_.astype(int)):
                probabilities.loc[valid.index, regime] = predicted[:, column]
        row_totals = probabilities.sum(axis=1, min_count=1).replace(0, np.nan)
        normalized = probabilities.div(row_totals, axis=0)
        return normalized.fillna(0).where(row_totals.notna(), axis=0)

    heuristic_features = [
        "atr_compression", "variance_ratio", "realized_vol_ratio", "price_efficiency"
    ]
    matrix = frame[heuristic_features].replace([np.inf, -np.inf], np.nan)
    breakout = (
        (frame.realized_vol_ratio > 1.45)
        & (frame.atr_compression > 1.15)
        & (frame.price_efficiency > 0.42)
    )
    trend = (
        (frame.price_efficiency > 0.48)
        & (frame.variance_ratio > 1.05)
        & ~breakout
    )
    labels = np.where(breakout, 2, np.where(trend, 0, 1))
    values = np.full((len(frame), 3), 0.14)
    values[np.arange(len(frame)), labels] = 0.72
    return pd.DataFrame(values, index=frame.index, columns=range(3)).where(
        matrix.notna().all(axis=1)
    )


def finite_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _serialise_dashboard(symbol: str, interval: str = INTERVAL) -> dict:
    ticker = SYMBOLS[symbol]
    downloaded = yf.download(
        ticker,
        period=PERIOD,
        interval=interval,
        auto_adjust=True,
        progress=False,
        threads=False,
    )
    if downloaded is None or downloaded.empty:
        raise RuntimeError(f"The data provider returned no recent {SUPPORTED_INTERVALS[interval]} bars.")
    downloaded = downloaded.copy()
    if isinstance(downloaded.columns, pd.MultiIndex):
        downloaded.columns = downloaded.columns.get_level_values(0)
    downloaded.columns = [
        str(column).strip().lower().replace(" ", "_")
        for column in downloaded.columns
    ]
    downloaded = downloaded.tail(BAR_LIMIT)
    frame = engineer_features(downloaded, interval=interval)

    trained_model = load_model()
    model = trained_model if interval == INTERVAL else None
    probabilities = classify(frame, model).dropna()
    latest = probabilities.iloc[-1] if not probabilities.empty else None
    regime_id = int(latest.idxmax()) if latest is not None else None
    current = frame.iloc[-1]

    bars = []
    for stamp, candle in downloaded.iterrows():
        values = candle
        bars.append({
            "time": pd.Timestamp(stamp).isoformat(),
            "open": float(values["open"]),
            "high": float(values["high"]),
            "low": float(values["low"]),
            "close": float(values["close"]),
            "volume": float(values.get("volume", 0) or 0),
        })

    classified = probabilities.idxmax(axis=1) if not probabilities.empty else pd.Series(dtype=int)
    transition_indexes = [
        position for position in range(1, len(classified))
        if classified.iloc[position] != classified.iloc[position - 1]
    ]
    history = []
    recent_start = max(0, len(transition_indexes) - 8)
    recent_transitions = transition_indexes[recent_start:]
    for transition_number, position in enumerate(recent_transitions):
        stamp = classified.index[position]
        previous_transition = (
            transition_indexes[recent_start + transition_number - 1]
            if recent_start + transition_number > 0 else 0
        )
        prior_stamp = classified.index[previous_transition]
        history.append({
            "time": pd.Timestamp(stamp).isoformat(),
            "regime_id": int(classified.iloc[position]),
            "confidence": float(probabilities.iloc[position].max()),
            "duration_minutes": max(
                0, int((pd.Timestamp(stamp) - pd.Timestamp(prior_stamp)).total_seconds() // 60)
            ),
        })

    importance = None
    if model is not None and hasattr(model, "named_steps"):
        classifier = model.named_steps.get("randomforestclassifier")
        if classifier is not None and hasattr(classifier, "feature_importances_"):
            model_features = getattr(model, "feature_names_in_", FEATURES)
            importance = [
                {"name": name, "value": float(value)}
                for name, value in zip(model_features, classifier.feature_importances_)
            ]

    if model is not None:
        model_status = {
            "available": True,
            "trained_model_available": True,
            "name": "Random Forest",
            "detail": f"Trained model · {SUPPORTED_INTERVALS[INTERVAL]}",
        }
    elif trained_model is not None:
        model_status = {
            "available": False,
            "trained_model_available": True,
            "name": "Heuristic fallback",
            "detail": f"Model is trained for {SUPPORTED_INTERVALS[INTERVAL]} bars; using heuristic rules for this interval.",
        }
    else:
        model_status = {
            "available": False,
            "trained_model_available": False,
            "name": "Heuristic fallback",
            "detail": "No trained model is available; using heuristic rules.",
        }

    return {
        "symbol": symbol,
        "ticker": ticker,
        "interval": interval,
        "interval_label": SUPPORTED_INTERVALS[interval],
        "generated_at": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(),
        "latest_timestamp": pd.Timestamp(frame.index[-1]).isoformat(),
        "bar_count": len(bars),
        "bars": bars,
        "regime": ({
            "id": regime_id,
            "name": REGIME_NAMES[regime_id],
            "confidence": float(latest.max()),
            "probabilities": [float(latest.get(index, 0)) for index in range(3)],
        } if latest is not None else None),
        "classification_error": (
            None if latest is not None else "No complete feature row is available for model inference."
        ),
        "features": {
            "atr_compression": finite_number(current.atr_compression),
            "opening_range_width": finite_number(current.opening_range_width),
            "vwap_dispersion": finite_number(current.vwap_dispersion),
            "variance_ratio": finite_number(current.variance_ratio),
            "realized_vol_ratio": finite_number(current.realized_vol_ratio),
            "price_efficiency": finite_number(current.price_efficiency),
            "volatility_score": finite_number(current.volatility_score),
        },
        "history": history,
        "feature_importance": importance,
        "model": model_status,
    }


@app.get("/")
def dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"status": "online"}


@app.get("/api/dashboard")
def get_dashboard(
    symbol: str = Query(default="NIFTY 50"),
    interval: str = Query(default=INTERVAL),
    force_refresh: bool = Query(default=False),
):
    if symbol not in SYMBOLS:
        raise HTTPException(status_code=400, detail="Choose a supported market symbol.")
    if interval not in SUPPORTED_INTERVALS:
        if interval == "5s":
            detail = "Five-second bars are unavailable from Yahoo Finance."
        else:
            choices = ", ".join(SUPPORTED_INTERVALS)
            detail = f"Unsupported interval. Choose one of: {choices}."
        raise HTTPException(status_code=400, detail=detail)

    now = time.monotonic()
    cache_key = (symbol, interval)
    with _cache_lock:
        cached = _cache.get(cache_key)
        if not force_refresh and cached and now - cached[0] < CACHE_SECONDS:
            return cached[1]

    try:
        result = _serialise_dashboard(symbol, interval)
    except Exception as exc:
        logger.exception("Unable to load RegimeX market data for %s", symbol)
        raise HTTPException(
            status_code=503,
            detail=f"Market data unavailable: {exc}",
        ) from exc

    with _cache_lock:
        _cache[cache_key] = (time.monotonic(), result)
    return result
