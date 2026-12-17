"""Tests for OHLCV validation, technical indicators, and causal feature engineering."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from features import compute_heikin_ashi, engineer_features, validate_ohlcv
from tests.conftest import make_synthetic_ohlcv


def test_validate_ohlcv_handles_multiindex_duplicates_and_nans():
    df = make_synthetic_ohlcv(50)
    # Wrap columns in yfinance-style MultiIndex
    df.columns = pd.MultiIndex.from_tuples([(c, "^NSEI") for c in df.columns])
    # Inject duplicate index and NaN row
    bad = pd.concat([df, df.iloc[[-1]]])
    bad.iloc[3, 0] = np.nan
    clean = validate_ohlcv(bad)

    assert len(clean) == 49
    assert list(clean.columns) == ["open", "high", "low", "close", "volume"]
    assert (clean["high"] >= clean[["open", "close"]].max(axis=1)).all()
    assert (clean["low"] <= clean[["open", "close"]].min(axis=1)).all()


def test_technical_indicators_and_ranges():
    df = make_synthetic_ohlcv(180)
    frame = engineer_features(df, interval="5m", market_tz="Asia/Kolkata")

    required_cols = [
        "rsi", "atr", "vwap", "ema_9", "ema_21", "ema_50", "adx",
        "bb_upper", "bb_middle", "bb_lower", "bb_width",
        "atr_compression", "opening_range_width", "vwap_dispersion",
        "variance_ratio", "realized_vol_ratio", "price_efficiency", "volatility_score",
    ]
    for col in required_cols:
        assert col in frame.columns

    valid_rsi = frame["rsi"].dropna()
    assert (valid_rsi >= 0).all() and (valid_rsi <= 100).all()

    valid_adx = frame["adx"].dropna()
    assert (valid_adx >= 0).all() and (valid_adx <= 100).all()

    valid_bb = frame.dropna(subset=["bb_upper", "bb_middle", "bb_lower"])
    assert (valid_bb["bb_upper"] >= valid_bb["bb_middle"]).all()
    assert (valid_bb["bb_middle"] >= valid_bb["bb_lower"]).all()


def test_strict_causality_no_future_leakage():
    df = make_synthetic_ohlcv(160)
    full = engineer_features(df, interval="5m", market_tz="Asia/Kolkata")
    cutoff = 100
    prefix = engineer_features(df.iloc[:cutoff], interval="5m", market_tz="Asia/Kolkata")

    # Features at the cutoff bar must be identical whether future bars exist or not
    cols = [
        "atr_compression", "opening_range_width", "vwap_dispersion",
        "variance_ratio", "realized_vol_ratio", "price_efficiency",
        "rsi", "adx", "ema_9", "ema_21", "bb_upper", "bb_lower",
    ]
    for col in cols:
        a = prefix[col].iloc[-1]
        b = full[col].iloc[cutoff - 1]
        if pd.isna(a) and pd.isna(b):
            continue
        assert np.isclose(a, b, rtol=1e-9, atol=1e-9), f"Leakage detected in {col}: {a} vs {b}"


@pytest.mark.parametrize("interval,freq", [("1m", "1min"), ("5m", "5min"), ("15m", "15min"), ("1h", "1h"), ("1d", "1D")])
def test_multiple_intervals_supported(interval, freq):
    df = make_synthetic_ohlcv(120, freq=freq)
    frame = engineer_features(df, interval=interval)
    assert not frame.empty
    assert frame["atr"].notna().sum() > 50


def test_heikin_ashi_computation():
    df = make_synthetic_ohlcv(60)
    ha = compute_heikin_ashi(df)
    assert len(ha) == 60
    assert (ha["high"] >= ha[["open", "close"]].max(axis=1)).all()
    assert (ha["low"] <= ha[["open", "close"]].min(axis=1)).all()
