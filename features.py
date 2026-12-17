"""Vectorized OHLCV validation, technical indicators, and causal feature engineering."""
from __future__ import annotations

import numpy as np
import pandas as pd

from config import FEATURES, INTERVAL_SECONDS


def _normalise_columns(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None or frame.empty:
        raise ValueError("OHLCV data is empty.")
    data = frame.copy()
    if isinstance(data.columns, pd.MultiIndex):
        # Handle yfinance multi-index (Price, Ticker) or (Ticker, Price)
        lvl0 = [str(c).strip().lower().replace(" ", "_") for c in data.columns.get_level_values(0)]
        if {"open", "high", "low", "close"}.issubset(set(lvl0)):
            data.columns = data.columns.get_level_values(0)
        else:
            data.columns = data.columns.get_level_values(-1)

    data.columns = [str(c).strip().lower().replace(" ", "_") for c in data.columns]
    aliases = {"adj_close": "close", "vol": "volume", "datetime": "timestamp", "date": "timestamp"}
    data = data.rename(columns=aliases)

    # Deduplicate columns if both close and adj_close existed
    data = data.loc[:, ~data.columns.duplicated(keep="first")]

    if "timestamp" in data.columns and not isinstance(data.index, pd.DatetimeIndex):
        data.index = pd.to_datetime(data["timestamp"], utc=True, errors="coerce")

    required = {"open", "high", "low", "close"}
    missing = required.difference(data.columns)
    if missing:
        raise ValueError(f"OHLCV data is missing columns: {', '.join(sorted(missing))}")
    if "volume" not in data.columns:
        data["volume"] = 0.0

    data = data.loc[:, ["open", "high", "low", "close", "volume"]].copy()
    for col in data.columns:
        data[col] = pd.to_numeric(data[col], errors="coerce")

    if not isinstance(data.index, pd.DatetimeIndex):
        data.index = pd.to_datetime(data.index, utc=True, errors="coerce")
    elif data.index.tz is None:
        data.index = data.index.tz_localize("UTC")
    else:
        data.index = data.index.tz_convert("UTC")

    data = data[data.index.notna()]
    data = data.dropna(subset=["open", "high", "low", "close"])
    data = data[(data["open"] > 0) & (data["high"] > 0) & (data["low"] > 0) & (data["close"] > 0)]
    data["volume"] = data["volume"].fillna(0.0).clip(lower=0.0)
    data = data[~data.index.duplicated(keep="last")].sort_index()
    if data.empty:
        raise ValueError("No valid OHLCV bars remain after validation.")
    return data


def validate_ohlcv(frame: pd.DataFrame) -> pd.DataFrame:
    """Validate and normalize OHLCV candles, enforcing high/low consistency."""
    d = _normalise_columns(frame)
    # Enforce consistent high/low envelope if minor feed ticks inverted them
    max_oc = np.maximum(d["open"], d["close"])
    min_oc = np.minimum(d["open"], d["close"])
    d["high"] = np.maximum(d["high"], max_oc)
    d["low"] = np.minimum(d["low"], min_oc)
    return d


def _interval_to_seconds(interval: str) -> int:
    if interval in INTERVAL_SECONDS:
        return INTERVAL_SECONDS[interval]
    if interval.endswith("m"):
        return int(interval[:-1]) * 60
    if interval.endswith("s"):
        return int(interval[:-1])
    if interval.endswith("h"):
        return int(interval[:-1]) * 3600
    if interval.endswith("d"):
        return int(interval[:-1]) * 86400
    raise ValueError(f"Unsupported bar interval: {interval}")


def compute_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # When avg_loss is 0 and avg_gain > 0, RSI is 100
    rsi = rsi.where(avg_loss != 0.0, np.where(avg_gain > 0.0, 100.0, 50.0))
    return rsi.clip(0.0, 100.0)


def compute_adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> tuple[pd.Series, pd.Series, pd.Series]:
    prev_high = high.shift(1)
    prev_low = low.shift(1)
    prev_close = close.shift(1)

    up_move = high - prev_high
    down_move = prev_low - low
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=high.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=high.index)

    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)

    atr_w = tr.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean().replace(0.0, np.nan)
    plus_di = 100.0 * (plus_dm.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean() / atr_w)
    minus_di = 100.0 * (minus_dm.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean() / atr_w)

    dx = 100.0 * ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan))
    adx = dx.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean().clip(0.0, 100.0)
    return adx, plus_di.clip(0.0, 100.0), minus_di.clip(0.0, 100.0)


def engineer_features(ohlcv: pd.DataFrame, interval: str = "5m", market_tz: str = "UTC") -> pd.DataFrame:
    """Return aligned technical indicators and strictly causal regime features.

    Every feature at bar t depends only on observations <= t (zero lookahead leakage).
    """
    d = validate_ohlcv(ohlcv)
    close, high, low, volume = d["close"], d["high"], d["low"], d["volume"]

    # --- ATR & Volatility Compression ---
    prev_close = close.shift(1)
    true_range = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    atr = true_range.rolling(14, min_periods=5).mean()
    atr_long = true_range.rolling(60, min_periods=20).mean()
    d["atr"] = atr
    d["atr_60"] = atr_long
    d["atr_compression"] = (atr / atr_long.replace(0, np.nan)).clip(0, 5)

    # --- Session-causal Opening Range Width (first 30 min, expanding safely with no future bar peek) ---
    local_index = d.index.tz_convert(market_tz) if d.index.tz is not None else d.index
    session = pd.Series(local_index.date, index=d.index)
    bar_seconds = _interval_to_seconds(interval)
    if bar_seconds >= 3600:
        # For 1h/1d bars, opening range is just the bar's own H-L range normalized by close
        d["opening_range_width"] = ((high - low) / close.replace(0, np.nan)).clip(0, 0.5)
    else:
        opening_range_bars = max(1, int(np.ceil(30 * 60 / bar_seconds)))
        bar_in_session = session.groupby(session).cumcount()
        # Mask highs/lows after the opening window so cumulative max/min freezes cleanly after opening_range_bars
        masked_high = high.where(bar_in_session < opening_range_bars)
        masked_low = low.where(bar_in_session < opening_range_bars)
        running_high = masked_high.groupby(session).cummax().groupby(session).ffill()
        running_low = masked_low.groupby(session).cummin().groupby(session).ffill()
        d["opening_range_width"] = ((running_high - running_low) / close.replace(0, np.nan)).clip(0, 0.5)

    # --- VWAP & Dispersion ---
    typical = (high + low + close) / 3.0
    pv = typical * volume
    cum_v = volume.groupby(session).cumsum().replace(0, np.nan)
    vwap = pv.groupby(session).cumsum() / cum_v
    d["vwap"] = vwap
    d["vwap_dispersion"] = ((close - vwap).abs() / atr.replace(0, np.nan)).clip(0, 20)

    # --- Exponential Moving Averages ---
    d["ema_9"] = close.ewm(span=9, adjust=False).mean()
    d["ema_21"] = close.ewm(span=21, adjust=False).mean()
    d["ema_50"] = close.ewm(span=50, adjust=False).mean()
    d["ema_trend_slope"] = ((d["ema_9"] - d["ema_21"]) / atr.replace(0, np.nan)).clip(-5, 5)

    # --- RSI (14) ---
    d["rsi"] = compute_rsi(close, period=14)
    d["rsi_norm"] = ((d["rsi"] - 50.0) / 50.0).clip(-1, 1)

    # --- ADX (14) & Directional Indicators ---
    adx, plus_di, minus_di = compute_adx(high, low, close, period=14)
    d["adx"] = adx
    d["plus_di"] = plus_di
    d["minus_di"] = minus_di
    d["adx_norm"] = (adx / 100.0).clip(0, 1)

    # --- Bollinger Bands (20, 2.0) ---
    bb_mid = close.rolling(20, min_periods=10).mean()
    bb_std = close.rolling(20, min_periods=10).std(ddof=0)
    d["bb_middle"] = bb_mid
    d["bb_upper"] = bb_mid + 2.0 * bb_std
    d["bb_lower"] = bb_mid - 2.0 * bb_std
    d["bb_width"] = ((d["bb_upper"] - d["bb_lower"]) / bb_mid.replace(0, np.nan)).clip(0, 1)
    bb_span = (d["bb_upper"] - d["bb_lower"]).replace(0, np.nan)
    d["bb_percent_b"] = ((close - d["bb_lower"]) / bb_span).clip(-0.5, 1.5)

    # --- Return Structure, Variance Ratio, Realized Vol & Price Efficiency ---
    returns = close.pct_change()
    one_var = returns.rolling(60, min_periods=25).var()
    six_return = close.pct_change(6)
    six_var = six_return.rolling(60, min_periods=25).var()
    d["variance_ratio"] = (six_var / (6.0 * one_var).replace(0, np.nan)).clip(0, 5)

    rv_short = returns.rolling(12, min_periods=6).std() * np.sqrt(12)
    rv_long = returns.rolling(60, min_periods=20).std() * np.sqrt(60)
    d["realized_vol_ratio"] = (rv_short / rv_long.replace(0, np.nan)).clip(0, 8)
    d["realized_vol_short"] = rv_short
    d["realized_vol_long"] = rv_long

    net_move = (close - close.shift(12)).abs()
    path = close.diff().abs().rolling(12, min_periods=8).sum()
    d["price_efficiency"] = (net_move / path.replace(0, np.nan)).clip(0, 1)
    d["momentum_roc"] = six_return.clip(-0.5, 0.5)
    d["returns"] = returns
    d["volatility_score"] = (d["realized_vol_ratio"] * d["atr_compression"]).clip(0, 20)

    return d.replace([np.inf, -np.inf], np.nan)


def compute_heikin_ashi(ohlcv: pd.DataFrame) -> pd.DataFrame:
    """Compute Heikin-Ashi OHLC candles from validated standard OHLCV."""
    d = validate_ohlcv(ohlcv)
    ha_close = (d["open"] + d["high"] + d["low"] + d["close"]) / 4.0
    ha_open = np.zeros(len(d), dtype=float)
    ha_open[0] = (d["open"].iloc[0] + d["close"].iloc[0]) / 2.0
    for i in range(1, len(d)):
        ha_open[i] = (ha_open[i - 1] + ha_close.iloc[i - 1]) / 2.0
    ha_high = np.maximum(d["high"].to_numpy(), np.maximum(ha_open, ha_close.to_numpy()))
    ha_low = np.minimum(d["low"].to_numpy(), np.minimum(ha_open, ha_close.to_numpy()))
    return pd.DataFrame(
        {
            "open": ha_open,
            "high": ha_high,
            "low": ha_low,
            "close": ha_close.to_numpy(),
            "volume": d["volume"].to_numpy(),
        },
        index=d.index,
    )


def feature_matrix(ohlcv: pd.DataFrame, interval: str = "5m") -> pd.DataFrame:
    """Clean model feature matrix preserving source timestamp index."""
    f = engineer_features(ohlcv, interval=interval)[FEATURES]
    return f.replace([np.inf, -np.inf], np.nan).dropna(how="all")
